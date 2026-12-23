'use strict';

/**
 * スプレッドシートの売上データを集計し、毎朝メールで日報を送る Google Apps Script。
 *
 * 使い方:
 *   1. このファイルと logic.js（Logic.gs として）を Apps Script プロジェクトに貼り付ける
 *   2. CONFIG の宛先メールアドレスを書き換える
 *   3. sendTestReport() を一度実行して権限を許可し、メールが届くか確認する
 *   4. setupDailyTrigger() を実行して毎朝の自動送信を設定する
 *
 * 集計・整形のロジックは Logic.gs（logic.js）の純粋関数に分離してあり、
 * Node.js のテストで検証しています。
 */

var CONFIG = {
  // 売上データのあるシート名
  SHEET_NAME: '売上',
  // 日報の宛先（複数可）。example.com のままでは送信されません。
  RECIPIENTS: ['you@example.com'],
  // エラー通知先。空欄の場合は RECIPIENTS の先頭に送ります。
  ADMIN_EMAIL: '',
  // 送信時刻（時）。トリガーはこの時刻の1時間以内（例: 8時台）に実行されます。
  REPORT_HOUR: 8,
  TIME_ZONE: 'Asia/Tokyo',
  // 読み取る最大データ行数。超えたらエラー通知します。
  // 売上を追記し続ける場合は、年次でシートをアーカイブするか値を上げてください。
  MAX_ROWS: 10000,
  // 読み取る最大列数。遠い列の迷子の値で巨大な範囲を読まないため。
  MAX_COLUMNS: 50,
  // 再送したい日付（'YYYY-MM-DD'）。resendReport() 実行時に使います。
  RESEND_DATE: '',
  // 送信者名として表示する名前
  SENDER_NAME: '売上日報'
};

// シートの列名と内部フィールドの対応。列の並び順が変わっても動くよう名前で引く。
var COLUMN_MAP = {
  date: '日付',
  product: '商品',
  category: 'カテゴリ',
  quantity: '数量',
  amount: '金額'
};

var SENT_DATES_KEY = 'sentDates'; // 送信済み日付のJSON配列（直近31日分）
var MAX_SENT_DATES_KEPT = 31;

/**
 * 毎朝トリガーから呼ばれるメイン処理。前日分を集計して送信する。
 * 同じ対象日を二度送らないよう、送信済みの日付を PropertiesService に記録する。
 */
function sendDailyReport() {
  runDailyReport_({ isTest: false, force: false });
}

/**
 * 動作確認用。前日分の日報を件名に【テスト】を付けて送る。
 * 重複送信防止の記録は更新しないため、本番送信には影響しない。
 */
function sendTestReport() {
  runDailyReport_({ isTest: true, force: false });
}

/**
 * 指定日の日報を強制再送する。欠落日やバウンス時の救済用。
 * CONFIG.RESEND_DATE に 'YYYY-MM-DD' を設定してから実行する。
 * 送信済み記録にも追加されるため、その日の通常送信とは重複しない。
 */
function resendReport() {
  if (!isValidDateKey(CONFIG.RESEND_DATE)) {
    throw new Error('CONFIG.RESEND_DATE に再送したい日付（YYYY-MM-DD）を設定してください');
  }
  runDailyReport_({ isTest: false, force: true, targetDateKey: CONFIG.RESEND_DATE });
}

/**
 * 毎朝 CONFIG.REPORT_HOUR 時台に sendDailyReport を実行するトリガーを設定する。
 * 既存の sendDailyReport 用トリガーは作り直すため、何度実行しても重複しない。
 */
function setupDailyTrigger() {
  validateConfig_();
  removeDailyTrigger();
  ScriptApp.newTrigger('sendDailyReport')
    .timeBased()
    .everyDays(1)
    .atHour(CONFIG.REPORT_HOUR)
    .inTimezone(CONFIG.TIME_ZONE)
    .create();
  Logger.log('トリガーを設定しました: 毎日 ' + CONFIG.REPORT_HOUR + '時台（' + CONFIG.TIME_ZONE + '）');
}

/** sendDailyReport 用のトリガーをすべて削除する。 */
function removeDailyTrigger() {
  ScriptApp.getProjectTriggers().forEach(function (trigger) {
    if (trigger.getHandlerFunction() === 'sendDailyReport') {
      ScriptApp.deleteTrigger(trigger);
    }
  });
}

function runDailyReport_(options) {
  var targetDateKey = options.targetDateKey || null;
  // トリガーの重複実行や手動実行との競合で二重送信しないようロックする。
  var lock = LockService.getScriptLock();
  if (!lock.tryLock(30000)) {
    if (options.isTest) {
      Logger.log('別の実行が進行中のためテスト送信をスキップしました');
      return;
    }
    // 本番実行が競合で欠落しないよう、エラーとして通知する。
    var lockError = new Error('別の実行が進行中のため日報を送信できませんでした');
    notifyAdminOfError_(targetDateKey || '(対象日未確定)', lockError);
    throw lockError;
  }
  try {
    validateConfig_();
    if (!targetDateKey) targetDateKey = yesterdayKey_();
    var properties = PropertiesService.getScriptProperties();
    var sentDates = readSentDates_(properties);

    if (!options.isTest && !options.force && sentDates.indexOf(targetDateKey) !== -1) {
      Logger.log(targetDateKey + ' 分は送信済みのためスキップしました');
      return;
    }

    var rows = readSalesRows_();
    var summary = aggregateSales(rows, targetDateKey);
    var report = buildDailyReport(summary);

    MailApp.sendEmail({
      to: normalizedRecipients_().join(','),
      subject: (options.isTest ? '【テスト】' : '') + report.subject,
      body: report.body,
      name: CONFIG.SENDER_NAME
    });

    // 送信が成功してから記録する。記録前に失敗した場合は次回再送される
    // （送られないより、二重に届く方が日報としては安全なため）。
    if (!options.isTest) {
      writeSentDates_(properties, sentDates, targetDateKey);
    }
    Logger.log(targetDateKey + ' 分の日報を送信しました（' + summary.count + '件）');
  } catch (error) {
    notifyAdminOfError_(targetDateKey || '(対象日未確定)', error);
    throw error;
  } finally {
    lock.releaseLock();
  }
}

/** 送信済み日付の一覧を読む。旧形式（単一日付の文字列）にも対応する。 */
function readSentDates_(properties) {
  var raw = properties.getProperty(SENT_DATES_KEY) ||
    properties.getProperty('lastSentDate');
  if (!raw) return [];
  try {
    var parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) {
      return parsed.filter(function (d) { return isValidDateKey(d); });
    }
  } catch (e) {
    // 旧形式は日付文字列そのもの
  }
  return isValidDateKey(raw) ? [raw] : [];
}

function writeSentDates_(properties, sentDates, targetDateKey) {
  if (sentDates.indexOf(targetDateKey) === -1) sentDates.push(targetDateKey);
  sentDates.sort();
  properties.setProperty(
    SENT_DATES_KEY,
    JSON.stringify(sentDates.slice(-MAX_SENT_DATES_KEPT)));
}

/**
 * 売上シートを読み、ヘッダー名で列を特定して行オブジェクトの配列にする。
 * @return {Array<Object>} aggregateSales に渡せる形式の行
 */
function readSalesRows_() {
  var spreadsheet = SpreadsheetApp.getActiveSpreadsheet();
  if (!spreadsheet) {
    throw new Error('スプレッドシートに紐付いたプロジェクトで実行してください');
  }
  var sheet = spreadsheet.getSheetByName(CONFIG.SHEET_NAME);
  if (!sheet) {
    throw new Error('シート「' + CONFIG.SHEET_NAME + '」が見つかりません');
  }

  var lastRow = sheet.getLastRow();
  var lastColumn = sheet.getLastColumn();
  if (lastRow < 1 || lastColumn < 1) {
    throw new Error('シート「' + CONFIG.SHEET_NAME + '」が空です');
  }
  if (lastColumn > CONFIG.MAX_COLUMNS) {
    throw new Error(
      '列数が上限（' + CONFIG.MAX_COLUMNS + '列）を超えています: ' + lastColumn + '列');
  }
  if (lastRow - 1 > CONFIG.MAX_ROWS) {
    throw new Error(
      'データ行数が上限（' + CONFIG.MAX_ROWS + '行）を超えています: ' + (lastRow - 1) + '行');
  }

  var values = sheet.getRange(1, 1, lastRow, lastColumn).getValues();
  var header = values[0].map(function (cell) { return String(cell).trim(); });
  var columnIndex = {};
  Object.keys(COLUMN_MAP).forEach(function (field) {
    var index = header.indexOf(COLUMN_MAP[field]);
    if (index === -1) {
      throw new Error('必要な列「' + COLUMN_MAP[field] + '」が見つかりません');
    }
    if (header.lastIndexOf(COLUMN_MAP[field]) !== index) {
      throw new Error('列「' + COLUMN_MAP[field] + '」が重複しています');
    }
    columnIndex[field] = index;
  });

  var sheetTimeZone = spreadsheet.getSpreadsheetTimeZone();
  return values.slice(1).map(function (cells, i) {
    var dateCell = cells[columnIndex.date];
    return {
      rowNumber: i + 2, // ヘッダーが1行目なのでデータは2行目から
      // Dateセルはスプレッドシート表示上の日付を正とする。
      // スクリプト側TZで読むと、TZがずれている場合に日付が前後に寄るため。
      date: dateCell instanceof Date
        ? Utilities.formatDate(dateCell, sheetTimeZone, 'yyyy-MM-dd')
        : dateCell,
      product: cells[columnIndex.product],
      category: cells[columnIndex.category],
      quantity: cells[columnIndex.quantity],
      amount: cells[columnIndex.amount]
    };
  });
}

function yesterdayKey_() {
  var todayKey = Utilities.formatDate(new Date(), CONFIG.TIME_ZONE, 'yyyy-MM-dd');
  return addDaysToDateKey(todayKey, -1);
}

function isPlaceholderEmail_(email) {
  return /@(example\.(com|org|net)|[^@]+\.example\.(com|org|net))$/i.test(email);
}

/** 宛先を trim し、重複を取り除いて返す。 */
function normalizedRecipients_() {
  var seen = Object.create(null);
  var result = [];
  (CONFIG.RECIPIENTS || []).forEach(function (email) {
    if (typeof email !== 'string') return;
    var trimmed = email.trim();
    if (trimmed !== '' && !seen[trimmed]) {
      seen[trimmed] = true;
      result.push(trimmed);
    }
  });
  return result;
}

function validateConfig_() {
  var recipients = normalizedRecipients_();
  if (recipients.length === 0) {
    throw new Error('CONFIG.RECIPIENTS に宛先メールアドレスを設定してください');
  }
  recipients.forEach(function (email) {
    if (!isValidEmail(email) || isPlaceholderEmail_(email)) {
      throw new Error('CONFIG.RECIPIENTS のメールアドレスを実際の宛先に書き換えてください: ' + email);
    }
  });
  var adminEmail = typeof CONFIG.ADMIN_EMAIL === 'string' ? CONFIG.ADMIN_EMAIL.trim() : '';
  if (adminEmail !== '' && (!isValidEmail(adminEmail) || isPlaceholderEmail_(adminEmail))) {
    throw new Error('CONFIG.ADMIN_EMAIL が不正です: ' + CONFIG.ADMIN_EMAIL);
  }
  if (!Number.isInteger(CONFIG.REPORT_HOUR) ||
      CONFIG.REPORT_HOUR < 0 || CONFIG.REPORT_HOUR > 23) {
    throw new Error('CONFIG.REPORT_HOUR は0〜23の整数で指定してください');
  }
  if (typeof CONFIG.SHEET_NAME !== 'string' || CONFIG.SHEET_NAME.trim() === '') {
    throw new Error('CONFIG.SHEET_NAME を設定してください');
  }
  if (typeof CONFIG.SENDER_NAME !== 'string' || /[\r\n]/.test(CONFIG.SENDER_NAME)) {
    throw new Error('CONFIG.SENDER_NAME が不正です');
  }
  if (!Number.isInteger(CONFIG.MAX_ROWS) || CONFIG.MAX_ROWS <= 0 ||
      !Number.isInteger(CONFIG.MAX_COLUMNS) || CONFIG.MAX_COLUMNS <= 0) {
    throw new Error('CONFIG.MAX_ROWS / MAX_COLUMNS は正の整数で指定してください');
  }
  try {
    Utilities.formatDate(new Date(), CONFIG.TIME_ZONE, 'yyyy-MM-dd');
  } catch (e) {
    throw new Error('CONFIG.TIME_ZONE が不正です: ' + CONFIG.TIME_ZONE);
  }
}

/**
 * エラー発生時に管理者へ通知する。通知自体の失敗で元のエラーを隠さない。
 */
function notifyAdminOfError_(targetDateKey, error) {
  try {
    var adminEmail = (typeof CONFIG.ADMIN_EMAIL === 'string' && CONFIG.ADMIN_EMAIL.trim() !== '')
      ? CONFIG.ADMIN_EMAIL.trim()
      : normalizedRecipients_()[0];
    if (!adminEmail || !isValidEmail(adminEmail) || isPlaceholderEmail_(adminEmail)) {
      Logger.log('管理者メール未設定のためエラー通知を送れませんでした: ' + error);
      return;
    }
    var message = error && error.message ? error.message : String(error);
    var detail = error && error.stack ? String(error.stack) : message;
    detail = detail.replace(/[^\n\x20-\x7E\u00A0-\uFFFF]/g, ' ').slice(0, 1000);
    MailApp.sendEmail({
      to: adminEmail,
      subject: '【エラー】売上日報の送信に失敗しました（' + targetDateKey + ' 分）',
      body: [
        targetDateKey + ' 分の売上日報の送信に失敗しました。',
        '',
        'エラー内容:',
        detail,
        '',
        'スプレッドシートと CONFIG の設定を確認してください。',
        '修正後、sendDailyReport() を手動実行すれば再送できます。',
        '日付が変わってしまった分は、CONFIG.RESEND_DATE に日付を設定して',
        'resendReport() を実行してください。'
      ].join('\n'),
      name: CONFIG.SENDER_NAME
    });
  } catch (notifyError) {
    Logger.log('エラー通知の送信にも失敗しました: ' + notifyError);
  }
}

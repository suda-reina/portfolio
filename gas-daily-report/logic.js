'use strict';

/**
 * 日報の集計・整形ロジック（純粋関数のみ）。
 *
 * Google Apps Script ではこのファイルの内容を `Logic.gs` として貼り付けます。
 * Node.js では末尾の module.exports 経由でテストから読み込めます。
 * SpreadsheetApp / MailApp など GAS 固有の API はここでは使いません。
 */

var DATE_KEY_PATTERN_ = /^(\d{4})-(\d{2})-(\d{2})$/;
var DATE_CELL_PATTERN_ = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?$/;
var MAX_TEXT_LENGTH_ = 200;
var MAX_REPORT_LINES_ = 20;

/**
 * 'YYYY-MM-DD' 形式の日付キーが実在する日付かどうかを返す。
 * @param {*} value 判定する値
 * @return {boolean}
 */
function isValidDateKey(value) {
  if (typeof value !== 'string') return false;
  var match = DATE_KEY_PATTERN_.exec(value);
  if (!match) return false;
  return isRealDate_(Number(match[1]), Number(match[2]), Number(match[3]));
}

/**
 * 日付キーに日数を加算する。タイムゾーンの影響を受けないよう UTC で計算する。
 * @param {string} dateKey 'YYYY-MM-DD'
 * @param {number} days 加算する日数（負数可）
 * @return {string} 'YYYY-MM-DD'
 */
function addDaysToDateKey(dateKey, days) {
  if (!isValidDateKey(dateKey)) {
    throw new Error('不正な日付です: ' + dateKey);
  }
  if (!Number.isInteger(days)) {
    throw new Error('加算する日数は整数で指定してください: ' + days);
  }
  var parts = dateKey.split('-');
  var date = new Date(0);
  date.setUTCFullYear(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]) + days);
  return formatDateKey_(date.getUTCFullYear(), date.getUTCMonth() + 1, date.getUTCDate());
}

/**
 * スプレッドシートのセル値を日付キーに変換する。
 * Date オブジェクト（日付セル）と 'YYYY-MM-DD' / 'YYYY/MM/DD' 文字列に対応する。
 * 変換できない場合は null を返す。
 * @param {*} value セル値
 * @return {?string} 'YYYY-MM-DD' または null
 */
function parseDateCell(value) {
  if (value instanceof Date) {
    if (isNaN(value.getTime())) return null;
    // 日付セルは実行環境のタイムゾーンの 0 時として渡るため、ローカル日付で読む。
    return formatDateKey_(value.getFullYear(), value.getMonth() + 1, value.getDate());
  }
  if (typeof value !== 'string') return null;
  var match = DATE_CELL_PATTERN_.exec(value.trim());
  if (!match) return null;
  var year = Number(match[1]);
  var month = Number(match[2]);
  var day = Number(match[3]);
  if (!isRealDate_(year, month, day)) return null;
  if (match[4] !== undefined &&
      (Number(match[4]) > 23 || Number(match[5]) > 59 ||
       (match[6] !== undefined && Number(match[6]) > 59))) return null;
  return formatDateKey_(year, month, day);
}

/**
 * 金額セルを数値に変換する。カンマ区切り・円記号付き文字列にも対応する。
 * 空欄・真偽値・数値でない文字列・NaN・Infinity は null を返す。
 * 返金などのマイナス金額は許可する。
 * @param {*} value セル値
 * @return {?number}
 */
function parseAmount(value) {
  if (typeof value === 'number') {
    return isFinite(value) ? value : null;
  }
  if (typeof value !== 'string') return null;
  var text = value.trim();
  if (!/^-?[¥￥]?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?円?$/.test(text)) return null;
  var amount = Number(text.replace(/[¥￥円,]/g, ''));
  return isFinite(amount) ? amount : null;
}

/**
 * 数量セルを正の整数に変換する。変換できない場合は null を返す。
 * @param {*} value セル値
 * @return {?number}
 */
function parseQuantity(value) {
  if (typeof value === 'string') {
    var text = value.trim();
    if (!/^\d+$/.test(text)) return null;
    value = Number(text);
  }
  if (typeof value !== 'number' || !Number.isInteger(value) || value <= 0) return null;
  return value;
}

/**
 * 表示用テキストを整える。改行・制御文字を取り除き、長すぎる文字列を切り詰める。
 * メール本文への行の差し込み（見出しの偽装）を防ぐ。
 * @param {*} value セル値
 * @return {string}
 */
function sanitizeDisplayText(value) {
  if (value === null || value === undefined) return '';
  var text = String(value)
    .replace(/[\u0000-\u001F\u007F-\u009F\u2028\u2029\u202A-\u202E\u2066-\u2069]+/g, ' ')
    .trim();
  var chars = Array.from(text);
  if (chars.length > MAX_TEXT_LENGTH_) {
    text = chars.slice(0, MAX_TEXT_LENGTH_).join('') + '…';
  }
  return text;
}

/**
 * スプレッドシートへ書き戻す場合の数式インジェクション対策。
 * 先頭が = + - @ タブ CR の文字列にはシングルクォートを付けて文字列として扱わせる。
 * @param {*} value セル値
 * @return {*} 数値などはそのまま、危険な文字列はエスケープ済み文字列
 */
function sanitizeCellValue(value) {
  if (typeof value !== 'string') return value;
  if (/^\s*[=+\-@]/.test(value) || /^[\t\r]/.test(value)) return "'" + value;
  return value;
}

/**
 * メールアドレスとして最低限の形をしているか判定する。
 * @param {*} value 判定する値
 * @return {boolean}
 */
function isValidEmail(value) {
  if (typeof value !== 'string') return false;
  if (value.length > 254) return false;
  return /^[A-Za-z0-9.!#$%&'*+\/=?^_`{|}~-]+@[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$/.test(value.trim());
}

/**
 * 金額を「1,234円」形式に整形する。小数は四捨五入する。
 * @param {number} amount 金額
 * @return {string}
 */
function formatYen(amount) {
  var rounded = Math.sign(amount) * Math.round(Math.abs(amount));
  var sign = rounded < 0 ? '-' : '';
  var digits = Math.abs(rounded).toFixed(0);
  var grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return sign + grouped + '円';
}

/**
 * 対象日の売上行を集計する。
 *
 * @param {Array<Object>} rows 各行は {rowNumber, date, product, category, quantity, amount}。
 *   date / quantity / amount はセル値のまま（Date・数値・文字列）でよい。
 * @param {string} targetDateKey 集計対象日 'YYYY-MM-DD'
 * @return {Object} {
 *   date, totalAmount, totalQuantity, count,
 *   byCategory: [{category, count, quantity, amount}]（金額降順、同額は名前順）,
 *   errors: [{rowNumber, reason}], skippedOtherDate
 * }
 *   対象日以外の行は検証せず skippedOtherDate に数える。
 *   金額・日付が不正な行は集計から外し、それ以外の不備は金額を合計に
 *   含めたうえで errors に理由を残す（黙って捨てない）。
 */
function aggregateSales(rows, targetDateKey) {
  if (!Array.isArray(rows)) {
    throw new Error('rows は配列で指定してください');
  }
  if (!isValidDateKey(targetDateKey)) {
    throw new Error('不正な集計対象日です: ' + targetDateKey);
  }

  var summary = {
    date: targetDateKey,
    totalAmount: 0,
    totalQuantity: 0,
    count: 0,
    byCategory: [],
    errors: [],
    skippedOtherDate: 0
  };
  var categoryMap = Object.create(null);

  rows.forEach(function (row) {
    var rowNumber = row && Number.isInteger(row.rowNumber) ? row.rowNumber : null;
    var dateKey = row ? parseDateCell(row.date) : null;

    if (dateKey === null) {
      // 日付が読めない行は対象日かどうか判定できないため、エラーとして知らせる。
      // ただし全セル空欄の行はシート末尾の余白として黙って読み飛ばす。
      if (!isBlankRow_(row)) {
        summary.errors.push({ rowNumber: rowNumber, reason: '日付が不正です（集計対象外）' });
      }
      return;
    }
    if (dateKey !== targetDateKey) {
      summary.skippedOtherDate += 1;
      return;
    }

    var product = sanitizeDisplayText(row.product);
    var category = sanitizeDisplayText(row.category);
    var quantity = parseQuantity(row.quantity);
    var amount = parseAmount(row.amount);

    if (amount === null) {
      // 金額が読めない行だけは合計に入れられないため除外する。
      summary.errors.push({ rowNumber: rowNumber, reason: '金額が不正です（集計対象外）' });
      return;
    }
    // 商品名・カテゴリ・数量の不備は、金額を合計から落とさずに知らせる。
    if (product === '') {
      summary.errors.push({ rowNumber: rowNumber, reason: '商品名が空欄です' });
    }
    if (category === '') {
      summary.errors.push({ rowNumber: rowNumber, reason: 'カテゴリが空欄です（未分類として集計）' });
      category = '未分類';
    }
    if (quantity === null) {
      summary.errors.push({ rowNumber: rowNumber, reason: '数量が不正です（数量0として集計）' });
      quantity = 0;
    }

    summary.count += 1;
    summary.totalQuantity += quantity;
    summary.totalAmount += amount;

    if (!categoryMap[category]) {
      categoryMap[category] = { category: category, count: 0, quantity: 0, amount: 0 };
    }
    categoryMap[category].count += 1;
    categoryMap[category].quantity += quantity;
    categoryMap[category].amount += amount;
  });

  summary.byCategory = Object.keys(categoryMap)
    .map(function (key) { return categoryMap[key]; })
    .sort(function (a, b) {
      if (b.amount !== a.amount) return b.amount - a.amount;
      return a.category < b.category ? -1 : (a.category > b.category ? 1 : 0);
    });

  return summary;
}

/**
 * 集計結果から日報メールの件名と本文（プレーンテキスト）を作る。
 * @param {Object} summary aggregateSales の戻り値
 * @return {{subject: string, body: string}}
 */
function buildDailyReport(summary) {
  var subject = '【日報】' + summary.date + ' 売上 ' + formatYen(summary.totalAmount);
  var lines = [
    summary.date + ' の売上日報です。',
    '',
    '売上合計: ' + formatYen(summary.totalAmount),
    '取引件数: ' + summary.count + '件',
    '販売数量: ' + summary.totalQuantity + '点'
  ];

  if (summary.count === 0) {
    lines.push('', '対象日の売上データはありませんでした。');
  } else {
    lines.push('', '■ カテゴリ別');
    summary.byCategory.slice(0, MAX_REPORT_LINES_).forEach(function (item) {
      lines.push(
        '- ' + sanitizeDisplayText(item.category) + ': ' + formatYen(item.amount) +
        '（' + item.count + '件 / ' + item.quantity + '点）');
    });
    if (summary.byCategory.length > MAX_REPORT_LINES_) {
      lines.push('- ほか ' + (summary.byCategory.length - MAX_REPORT_LINES_) + 'カテゴリ（省略）');
    }
  }

  if (summary.errors.length > 0) {
    lines.push('', '■ 確認が必要な行（' + summary.errors.length + '件）');
    summary.errors.slice(0, MAX_REPORT_LINES_).forEach(function (error) {
      var where = error.rowNumber === null ? '行番号不明' : error.rowNumber + '行目';
      lines.push('- ' + where + ': ' + sanitizeDisplayText(error.reason));
    });
    if (summary.errors.length > MAX_REPORT_LINES_) {
      lines.push('- ほか ' + (summary.errors.length - MAX_REPORT_LINES_) + '件（省略）');
    }
    lines.push('スプレッドシートの該当行を確認してください。');
  }

  lines.push('', '※ このメールは Google Apps Script で自動送信されています。');
  return { subject: subject, body: lines.join('\n') };
}

function isRealDate_(year, month, day) {
  if (month < 1 || month > 12 || day < 1 || day > 31) return false;
  var date = new Date(0);
  date.setUTCFullYear(year, month - 1, day);
  return date.getUTCFullYear() === year &&
    date.getUTCMonth() === month - 1 &&
    date.getUTCDate() === day;
}

function formatDateKey_(year, month, day) {
  var yearText = String(year);
  while (yearText.length < 4) yearText = '0' + yearText;
  return yearText + '-' + pad2_(month) + '-' + pad2_(day);
}

function pad2_(number) {
  return (number < 10 ? '0' : '') + number;
}

function isBlankRow_(row) {
  if (!row) return true;
  return [row.date, row.product, row.category, row.quantity, row.amount]
    .every(function (value) {
      return value === null || value === undefined ||
        (typeof value === 'string' && value.trim() === '');
    });
}

// Node.js のテストから読み込むための export。GAS では module が無いため実行されない。
if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    isValidDateKey: isValidDateKey,
    addDaysToDateKey: addDaysToDateKey,
    parseDateCell: parseDateCell,
    parseAmount: parseAmount,
    parseQuantity: parseQuantity,
    sanitizeDisplayText: sanitizeDisplayText,
    sanitizeCellValue: sanitizeCellValue,
    isValidEmail: isValidEmail,
    formatYen: formatYen,
    aggregateSales: aggregateSales,
    buildDailyReport: buildDailyReport
  };
}

'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const logic = require('../logic.js');

function row(overrides) {
  return Object.assign({
    rowNumber: 2,
    date: '2026-12-22',
    product: 'コーヒー豆 200g',
    category: '食品',
    quantity: 2,
    amount: 2400
  }, overrides);
}

test('addDaysToDateKey: 月末・年末・うるう年をまたげる', () => {
  assert.equal(logic.addDaysToDateKey('2026-12-23', -1), '2026-12-22');
  assert.equal(logic.addDaysToDateKey('2027-01-01', -1), '2026-12-31');
  assert.equal(logic.addDaysToDateKey('2026-03-01', -1), '2026-02-28');
  assert.equal(logic.addDaysToDateKey('2028-03-01', -1), '2028-02-29'); // うるう年
  assert.equal(logic.addDaysToDateKey('2026-12-31', 1), '2027-01-01');
});

test('addDaysToDateKey: 不正な日付は例外', () => {
  assert.throws(() => logic.addDaysToDateKey('2026-02-30', -1));
  assert.throws(() => logic.addDaysToDateKey('2026/12/23', -1));
  assert.throws(() => logic.addDaysToDateKey('2026-12-23', 0.5));
});

test('parseDateCell: Date・文字列・不正値', () => {
  assert.equal(logic.parseDateCell(new Date(2026, 11, 22)), '2026-12-22');
  assert.equal(logic.parseDateCell('2026-12-22'), '2026-12-22');
  assert.equal(logic.parseDateCell('2026/12/2'), '2026-12-02');
  assert.equal(logic.parseDateCell(' 2026-12-22 '), '2026-12-22');
  assert.equal(logic.parseDateCell('2026-02-30'), null);
  assert.equal(logic.parseDateCell('2026-13-01'), null);
  assert.equal(logic.parseDateCell(''), null);
  assert.equal(logic.parseDateCell(20261222), null);
  assert.equal(logic.parseDateCell(new Date('invalid')), null);
});

test('parseAmount: 数値・カンマ・円記号・マイナス・不正値', () => {
  assert.equal(logic.parseAmount(2400), 2400);
  assert.equal(logic.parseAmount('2,400'), 2400);
  assert.equal(logic.parseAmount('¥2,400円'), 2400);
  assert.equal(logic.parseAmount(-1500), -1500); // 返金
  assert.equal(logic.parseAmount(''), null);
  assert.equal(logic.parseAmount('abc'), null);
  assert.equal(logic.parseAmount('12a34'), null);
  assert.equal(logic.parseAmount(true), null);
  assert.equal(logic.parseAmount(NaN), null);
  assert.equal(logic.parseAmount(Infinity), null);
  assert.equal(logic.parseAmount(null), null);
});

test('parseQuantity: 正の整数のみ', () => {
  assert.equal(logic.parseQuantity(3), 3);
  assert.equal(logic.parseQuantity('3'), 3);
  assert.equal(logic.parseQuantity(0), null);
  assert.equal(logic.parseQuantity(-1), null);
  assert.equal(logic.parseQuantity(1.5), null);
  assert.equal(logic.parseQuantity(''), null);
});

test('aggregateSales: 対象日だけをカテゴリ別に集計する', () => {
  const summary = logic.aggregateSales([
    row({ rowNumber: 2, category: '食品', quantity: 2, amount: 2400 }),
    row({ rowNumber: 3, category: '雑貨', quantity: 1, amount: 980 }),
    row({ rowNumber: 4, category: '食品', quantity: 3, amount: '3,600' }),
    row({ rowNumber: 5, date: '2026-12-21', amount: 99999 }) // 前日は対象外
  ], '2026-12-22');

  assert.equal(summary.count, 3);
  assert.equal(summary.totalAmount, 6980);
  assert.equal(summary.totalQuantity, 6);
  assert.equal(summary.skippedOtherDate, 1);
  assert.deepEqual(summary.byCategory, [
    { category: '食品', count: 2, quantity: 5, amount: 6000 },
    { category: '雑貨', count: 1, quantity: 1, amount: 980 }
  ]);
  assert.deepEqual(summary.errors, []);
});

test('aggregateSales: 空データでも集計できる', () => {
  const summary = logic.aggregateSales([], '2026-12-22');
  assert.equal(summary.count, 0);
  assert.equal(summary.totalAmount, 0);
  assert.deepEqual(summary.byCategory, []);
  assert.deepEqual(summary.errors, []);
});

test('aggregateSales: 不正行は集計から外して理由を残す', () => {
  const summary = logic.aggregateSales([
    row({ rowNumber: 2 }),
    row({ rowNumber: 3, amount: '' }),
    row({ rowNumber: 4, quantity: 0 }),
    row({ rowNumber: 5, product: '  ' }),
    row({ rowNumber: 6, category: '' }),
    row({ rowNumber: 7, date: '2026-02-30' }),
    row({ rowNumber: 8, date: '', product: '', category: '', quantity: '', amount: '' })
  ], '2026-12-22');

  // 金額・日付が不正な行だけ除外し、他は金額を合計に含めて知らせる
  assert.equal(summary.count, 4);
  assert.equal(summary.totalAmount, 9600);
  assert.deepEqual(summary.errors, [
    { rowNumber: 3, reason: '金額が不正です（集計対象外）' },
    { rowNumber: 4, reason: '数量が不正です（数量0として集計）' },
    { rowNumber: 5, reason: '商品名が空欄です' },
    { rowNumber: 6, reason: 'カテゴリが空欄です（未分類として集計）' },
    { rowNumber: 7, reason: '日付が不正です（集計対象外）' }
    // 8行目は全セル空欄のためエラーにしない
  ]);
});

test('aggregateSales: 返金（マイナス金額）も集計する', () => {
  const summary = logic.aggregateSales([
    row({ rowNumber: 2, amount: 2400 }),
    row({ rowNumber: 3, amount: -2400 })
  ], '2026-12-22');
  assert.equal(summary.totalAmount, 0);
  assert.equal(summary.count, 2);
});

test('aggregateSales: カテゴリ名の改行は取り除かれる', () => {
  const summary = logic.aggregateSales([
    row({ category: '食品\n■ 偽の見出し' })
  ], '2026-12-22');
  assert.equal(summary.byCategory[0].category, '食品 ■ 偽の見出し');
});

test('buildDailyReport: 件名と本文に合計・カテゴリ別・エラーが入る', () => {
  const summary = logic.aggregateSales([
    row({ rowNumber: 2, amount: 2400 }),
    row({ rowNumber: 3, amount: '不正' })
  ], '2026-12-22');
  const report = logic.buildDailyReport(summary);
  assert.equal(report.subject, '【日報】2026-12-22 売上 2,400円');
  assert.match(report.body, /売上合計: 2,400円/);
  assert.match(report.body, /- 食品: 2,400円（1件 \/ 2点）/);
  assert.match(report.body, /3行目: 金額が不正です/);
});

test('buildDailyReport: 売上ゼロの日も送れる文面になる', () => {
  const report = logic.buildDailyReport(logic.aggregateSales([], '2026-12-22'));
  assert.equal(report.subject, '【日報】2026-12-22 売上 0円');
  assert.match(report.body, /売上データはありませんでした/);
});

test('formatYen: 桁区切りとマイナス', () => {
  assert.equal(logic.formatYen(0), '0円');
  assert.equal(logic.formatYen(1234567), '1,234,567円');
  assert.equal(logic.formatYen(-1234), '-1,234円');
  assert.equal(logic.formatYen(1234.5), '1,235円');
});

test('sanitizeCellValue: 数式インジェクション対策', () => {
  assert.equal(logic.sanitizeCellValue('=SUM(A1:A2)'), "'=SUM(A1:A2)");
  assert.equal(logic.sanitizeCellValue('+1+1'), "'+1+1");
  assert.equal(logic.sanitizeCellValue('-1+1'), "'-1+1");
  assert.equal(logic.sanitizeCellValue('@SUM(A1)'), "'@SUM(A1)");
  assert.equal(logic.sanitizeCellValue('食品'), '食品');
  assert.equal(logic.sanitizeCellValue(2400), 2400);
});

test('isValidEmail: 形式チェック', () => {
  assert.equal(logic.isValidEmail('user@example.co.jp'), true);
  assert.equal(logic.isValidEmail('user@example'), false);
  assert.equal(logic.isValidEmail('user name@example.com'), false);
  assert.equal(logic.isValidEmail(''), false);
  assert.equal(logic.isValidEmail(null), false);
});

test('parseDateCell: 時刻付き文字列も日付として読む', () => {
  assert.equal(logic.parseDateCell('2026-12-22 10:30'), '2026-12-22');
  assert.equal(logic.parseDateCell('2026-12-22T23:59:59'), '2026-12-22');
  assert.equal(logic.parseDateCell('2026-12-22 25:00'), null);
});

test('parseAmount: 区切り文字の位置が不正な文字列は拒否', () => {
  assert.equal(logic.parseAmount('1,23'), null);
  assert.equal(logic.parseAmount('1円000'), null);
  assert.equal(logic.parseAmount('1 000'), null);
  assert.equal(logic.parseAmount('1,234,567'), 1234567);
});

test('sanitizeDisplayText: 制御文字・行区切り・切り詰め', () => {
  assert.equal(logic.sanitizeDisplayText('食品\u2028■偽見出し'), '食品 ■偽見出し');
  assert.equal(logic.sanitizeDisplayText('a\u202Eb'), 'a b');
  assert.equal(logic.sanitizeDisplayText(null), '');
  const long = logic.sanitizeDisplayText('あ'.repeat(199) + '🍰🍰');
  assert.equal(Array.from(long).length, 201); // 200文字 + 省略記号、絵文字が壊れない
  assert.ok(long.endsWith('…'));
});

test('aggregateSales: 同額カテゴリは名前順、__proto__ でも壊れない', () => {
  const summary = logic.aggregateSales([
    row({ rowNumber: 2, category: '雑貨', amount: 1000 }),
    row({ rowNumber: 3, category: '食品', amount: 1000 }),
    row({ rowNumber: 4, category: '__proto__', amount: 500 })
  ], '2026-12-22');
  assert.deepEqual(summary.byCategory.map((c) => c.category), ['雑貨', '食品', '__proto__']);
  assert.equal(summary.totalAmount, 2500);
});

test('buildDailyReport: カテゴリとエラーは20件で省略される', () => {
  const rows = [];
  for (let i = 0; i < 25; i++) {
    rows.push(row({ rowNumber: i + 2, category: 'カテゴリ' + i, amount: 100 }));
    rows.push(row({ rowNumber: 100 + i, amount: '不正' }));
  }
  const report = logic.buildDailyReport(logic.aggregateSales(rows, '2026-12-22'));
  assert.match(report.body, /ほか 5カテゴリ（省略）/);
  assert.match(report.body, /ほか 5件（省略）/);
});

test('サンプルCSVを集計するとREADMEの例と一致する', () => {
  const fs = require('node:fs');
  const path = require('node:path');
  const csv = fs.readFileSync(path.join(__dirname, '..', 'sample_data', 'sales.csv'), 'utf8');
  const lines = csv.trim().split('\n');
  const rows = lines.slice(1).map((line, i) => {
    const [date, product, category, quantity, amount] = line.split(',');
    return { rowNumber: i + 2, date, product, category, quantity, amount };
  });
  const summary = logic.aggregateSales(rows, '2026-12-22');
  assert.equal(summary.totalAmount, 9900);
  assert.equal(summary.count, 5);
  assert.equal(summary.totalQuantity, 9);
  assert.deepEqual(summary.errors, [
    { rowNumber: 7, reason: '金額が不正です（集計対象外）' }
  ]);
  const report = logic.buildDailyReport(summary);
  assert.equal(report.subject, '【日報】2026-12-22 売上 9,900円');
});

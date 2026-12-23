# Portfolio

業務自動化とAPI連携のサンプルと、小さなWebアプリの制作物集です。すべて架空データで動作し、会社の機密情報は含みません。

## Projects

### 1. [invoice-summary](invoice-summary/)

請求書CSVを読み込み、月別・取引先別・入金状況別の集計レポート（Excel）を自動生成するPythonツールです。重複した請求書番号、日付形式の誤り、金額の空欄をエラー一覧として抽出します。

### 2. [api-integration-sample](api-integration-sample/)

外部APIからデータを取得し、集計してCSVに出力するPythonサンプルです。リトライ（指数バックオフ）、エラー処理、ページネーションを含みます。APIキー不要のモックモードでそのまま実行できます。

### 3. [llm-inquiry-classifier](llm-inquiry-classifier/)

問い合わせメールをLLM APIで分類・要約し、返信案の下書きまで作ってCSV/Excelに記録するPythonツールです。APIキー不要のモックモードでそのまま実行でき、環境変数で実APIに切り替えられます。リトライとJSONパース失敗時のフォールバックを含みます。

### 4. [ai-damasare-check](ai-damasare-check/)

文章・イラスト・スライド・メニューがAI作か人間作かを当てる15問クイズです。人間作は生成AIが広まる前の実素材を使い、出典・ライセンスを明記しています。

▶ [遊んでみる](https://muse.ai/s/ainipian-saredu-tietuku-xqy75xbxe7mxv98/FGAXV93wtoDrGn3gdyGsNONN8LzVYC4hW96CpIeBaZQ)

### 5. [gas-daily-report](gas-daily-report/)

Googleスプレッドシートの売上データを集計し、毎朝メールで日報を送る
Google Apps Scriptサンプルです。重複送信防止、エラー通知、不正行の
明記を含み、集計ロジックはNode.jsでテストしています。

## Tech

- Python 3.10+ / JavaScript（Google Apps Script、Node.jsテスト）
- Excel・CSV集計の自動化、API連携、LLM連携、GAS定期実行・通知
- AIツールを活用した開発（生成コードの検証・修正・テストを含む）
- 実務経験: Java / JavaScript

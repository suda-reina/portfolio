# AIに騙され度チェック


> 公開版はこちら: https://muse.ai/s/ainipian-saredu-tietuku-xqy75xbxe7mxv98/FGAXV93wtoDrGn3gdyGsNONN8LzVYC4hW96CpIeBaZQ
> このリポジトリには素材の再配布条件の都合で本体HTML・画像素材は含めず、概要と出典・ライセンス情報のみを掲載しています。
文章・イラスト・スライド・お店のメニューがAI作か人間作かを当てる、15問の小さなWebクイズです。
カテゴリは文章5問、イラスト3問、スライド3問、メニュー4問です。
スライドとメニューは、日本語の実素材と、日本語テキスト入りのAI生成画像を使っています。

難易度はかなり高めに調整しています。

- 文章問題は小説を使わず、随筆・百科事典・行政解説など、書き手の主体が異なる人間作と、同じジャンルでAIが書いた文章を比べます。
- イラストは3問とも海辺の風景画で、2021年に人間が描いたデジタルイラスト1点と、同じ題材・色調で生成したAIイラスト2点です。
- AI作のスライド・メニューは日本語が自然に読め、明らかな生成ミスはありません。出典・注釈の有無や具体性の薄さが手がかりです。
- 人間作スライドは2022年以前に作成された実資料を使います。メニューは4問とも「印刷された日本語メニューの写真」にそろえ、人間作は2022年以前に撮影された実写真、AI作は印刷メニューを撮ったように自然な生成画像です。

**人間作はすべて実在の素材**（フリー素材・パブリックドメイン・著作権切れ文章・公共データ）で、
**AI作は実際に画像生成AIで生成した画像と、AIが執筆した文章**です。
モックや「人間っぽく作ったもの」は使っていません。

1問ごとに正誤と短い解説（出典・ライセンス付き）が表示され、最後に「AI耐性◯◯％」「上位◯％」と称号が表示されます。
結果はコピーしたり、X（旧Twitter）でシェアしたりできます。

## 使い方

`index.html` をブラウザで開くだけで遊べます。
画像は `index.html` にbase64で埋め込まれているため、単一ファイルでもプレビュー表示できます。
元の画像ファイルは `assets/` フォルダにも保存しています。
インストールやサーバーは不要です。

1. 表示された文章・イラスト・スライド・メニューを見る
2. 「AI作」か「人間作」かを選ぶ
3. 正誤と解説・出典を確認して次の問題へ
4. 15問終わると結果画面が表示される

## 技術

- HTML / CSS / JavaScript（`index.html` 1ファイル＋`assets/` の元画像）
- レスポンシブデザイン（スマホ表示対応）
- 結果コピー：Clipboard API
- Xシェア：`https://twitter.com/intent/tweet` へのリンク（投稿はユーザーが任意で行う）

## 出典・ライセンス一覧

### 人間作

| 素材 | 出典 | ライセンス |
|---|---|---|
| 寺田寅彦「茶わんの湯」の一節 | 青空文庫 https://www.aozora.gr.jp/cards/000042/files/2363_13807.html | 著作権切れ（パブリックドメイン）。ルビを省略 |
| 「富士山」の一節 | ウィキペディア日本語版、2022年12月21日17:53（JST）の旧版 https://ja.wikipedia.org/w/index.php?title=%E5%AF%8C%E5%A3%AB%E5%B1%B1&oldid=92996361 | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。脚注マーカーを省略。生成AI普及前の旧版を使用 |
| 「津波について」の解説文 | 気象庁ホームページ https://www.jma.go.jp/jma/kishou/know/faq/faq26.html | [公共データ利用規約（PDL1.0）](https://www.digital.go.jp/resources/open_data/public_data_license_v1.0)（CC BY 4.0互換）。出典記載が条件 |
| 海辺の城のイラスト `assets/human-illustration-island-2021.jpg` | David Revoy「An islands you can visit at low tide」（2021年2月15日制作）Wikimedia Commons https://commons.wikimedia.org/wiki/File:2021-02-15_An-islands-you-can-visit-at-low-tide_by-David-Revoy.jpg | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。生成AI普及前の作品なので人間が描いたものです。表示用に縮小 |
| 日本語スライド `assets/human-slide-wikidata-2017.jpg` | Yayamamo「Wikidata紹介」（2017年4月25日作成）Wikimedia Commons https://commons.wikimedia.org/wiki/File:Wikidata%E7%B4%B9%E4%BB%8BLinkedData20170425.pdf | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。生成AI普及前の資料なので人間が作ったものです。PDFの22ページ目を画像化し、表示用に縮小 |
| 日本語スライド `assets/human-slide-wikipedia-security-2010.jpg` | VZP10224「Wikipediaとセキュリティ ―信頼度を維持・向上するために―」（2010年12月11日作成）Wikimedia Commons https://commons.wikimedia.org/wiki/File:Secmomiji_20101211Wikimedia.pdf | [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/)。生成AI普及前の資料なので人間が作ったものです。PDFの10ページ目を画像化し、表示用に縮小 |
| 会席料理の印刷メニュー写真 `assets/human-menu-kaiseki-2015.jpg` | N509FZ「Kaiseki menu at Gonin Byakusho Japanese Restaurant」（2015年撮影）Wikimedia Commons https://commons.wikimedia.org/wiki/File:Kaiseki_menu_at_Gonin_Byakusho_Japanese_Restaurant_(20150822181300).jpg | [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)。生成AI普及前の写真なので人間が作ったものです。表示用に縮小 |
| コーヒーの印刷メニューカード写真 `assets/human-menu-coffee-2017.jpg` | whity「コーヒーMENU」（2017年撮影）Wikimedia Commons https://commons.wikimedia.org/wiki/File:%E3%82%B3%E3%83%BC%E3%83%92%E3%83%BCMENU_(36952131022).jpg | [CC BY 2.0](https://creativecommons.org/licenses/by/2.0/)。生成AI普及前の写真なので人間が作ったものです。表示用に縮小 |

CC BY-SA素材は、表示の際に作者名とライセンスを明記しています。
これらの素材を改変して再配布する場合は、同じライセンス（CC BY-SA）での配布が必要です。
メニュー写真は撮影者のライセンスに基づく利用で、写っている店名・商標等の権利を主張するものではありません。

### AI作

| 素材 | 生成方法 |
|---|---|
| 海辺の城と町の風景イラスト `assets/ai-illustration-castle.jpg` | 画像生成AIで生成 |
| 灯台のある海辺の町の風景イラスト `assets/ai-illustration-lighthouse.jpg` | 画像生成AIで生成 |
| 売上推移スライド `assets/ai-slide-sales.jpg` | 画像生成AIで生成（日本語テキスト入り） |
| 会席料理の印刷メニュー風画像 `assets/ai-menu-kaiseki-ja.jpg` | 画像生成AIで生成（日本語テキスト入り。酒・ビールの銘柄名と店名はすべて架空） |
| コーヒーの印刷メニューカード風画像 `assets/ai-menu-coffee-ja.jpg` | 画像生成AIで生成（日本語テキスト入り） |
| 文章2問（随筆風・行政解説風） | AIが執筆 |

## GitHub Pagesでの公開手順

1. GitHubに新しいリポジトリを作成する（例：`ai-damasare-check`）
2. このフォルダの `index.html`、`README.md`、`assets/` フォルダをリポジトリにpushする
3. リポジトリの Settings → Pages で、ブランチ（main）とフォルダ（/ root）を選んで保存する
4. 数分後、`https://<ユーザー名>.github.io/ai-damasare-check/` で公開される

※「上位◯％」はスコアに応じた目安の表示です。

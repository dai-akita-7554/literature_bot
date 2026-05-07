# literature_bot

PubMedから指定分野の新着文献を取得し、重複排除、関連性判定、日本語要約、タグ付け、Zotero登録準備までを自動化するMVPです。文献DB本体はZoteroに置き、ローカルのSQLiteは「処理済み文献」「実行履歴」「注釈」「Zotero登録済みキー」の状態管理に使います。

今回のMVPはPubMedのみ対応です。collector層を分けているため、後でarXiv、Crossref、Semantic Scholarを追加できます。

## セットアップ

Python 3.11以上を使います。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -U pip
python -m pip install -r requirements.txt
cp .env.example .env
cp config.example.yml config.yml
```

Windows PowerShellでは次のようにします。

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
Copy-Item config.example.yml config.yml
```

## .env設定

`.env` に認証情報を入れます。APIキーはコードやGitに入れないでください。

```dotenv
ZOTERO_API_KEY=replace_me
NCBI_EMAIL=your.email@example.com
NCBI_API_KEY=
CODEX_BACKEND=mock
CODEX_MODEL=gpt-5.3-codex
CODEX_BIN=
OPENAI_API_KEY=
```

`NCBI_EMAIL` はNCBI E-utilities利用時の連絡先として設定してください。`NCBI_API_KEY` は任意ですが、設定するとAPI制限に余裕が出ます。

## config.yml設定例

`config.example.yml` をコピーして、Zoteroの値を自分の環境に合わせます。

```yaml
zotero:
  library_type: user
  library_id: "123456"
  collection_key: ABCDEFGH

annotation:
  minimum_relevance_score: 3
  max_results: 25
  codex_backend: mock
  codex_model: gpt-5.3-codex

dry_run: true
data_dir: data
```

`library_type` は個人ライブラリなら `user`、グループなら `group` です。

## dry-run実行

最初は必ずdry-runで確認します。

```bash
python main.py --config config.yml --dry-run --max-results 10
```

dry-runではZotero APIへ登録しません。候補、注釈、Zotero登録予定JSON、Markdownレポートを `data/` 以下に保存します。`seen_papers` は更新しないため、同じ条件で再実行できます。

## 通常実行

`config.yml` の `dry_run: false` に変更し、`.env` に `ZOTERO_API_KEY` を設定して実行します。

```bash
python main.py --config config.yml
```

Zotero登録条件は次のすべてを満たす文献です。

- `is_relevant == true`
- `relevance_score >= minimum_relevance_score`
- `recommended_action == "keep"`

登録時には `status/to-review` タグを必ず付けるため、Zotero上で人間が最終確認できます。

## CLIオプション

```bash
python main.py \
  --config config.yml \
  --dry-run \
  --max-results 20 \
  --since 2026-01-01 \
  --skip-zotero \
  --skip-annotation
```

- `--config`: 設定ファイルのパス
- `--dry-run`: Zotero登録を行わない
- `--max-results`: 1回あたりの最大処理件数を上書き
- `--skip-zotero`: Zotero同期だけをスキップ
- `--skip-annotation`: Codex注釈をスキップし、全件manual_reviewにする
- `--since`: PubMed検索対象の開始日

## Codex SDK利用時の注意

既定の `CODEX_BACKEND=mock` はローカルの決定的な簡易判定です。dry-runとテストに向いています。

公式Codex Python SDKを使う場合は `CODEX_BACKEND=codex_sdk` にします。OpenAIのCodex SDKドキュメントでは、Python SDKは実験的で、ローカルCodex app-serverをJSON-RPCで制御し、ローカルのCodexリポジトリcheckoutが必要とされています。セットアップ例:

```bash
cd path/to/codex/sdk/python
python -m pip install -e .
```

必要に応じて `.env` に `CODEX_BIN` を指定します。

```dotenv
CODEX_BACKEND=codex_sdk
CODEX_MODEL=gpt-5.3-codex
CODEX_BIN=C:\path\to\codex.exe
```

代替として `CODEX_BACKEND=openai_responses` を使うと、OpenAI Python SDKのResponses APIで `CODEX_MODEL` を呼び出します。利用権限やモデル名は環境により異なるため、失敗した場合は `mock` に戻してパイプライン全体を先に確認してください。

## Zotero API key取得時の注意

Zotero Web APIのキーはZoteroのWeb設定から発行します。

- 個人ライブラリなら対象ユーザーの読み書き権限を付ける
- グループライブラリなら対象グループへの権限を確認する
- API keyは `.env` にだけ保存する
- `collection_key` はZotero Web APIやZotero URLから確認する

このツールはローカルDBの `zotero_items` と `seen_papers` を使って重複登録を避けます。

## 定期実行

cronで週次実行する例です。

```cron
0 8 * * MON cd /path/to/literature_bot && . .venv/bin/activate && python main.py --config config.yml >> data/reports/cron.log 2>&1
```

Windows Task Schedulerでは、週次トリガーを作り、操作に次を設定します。

- Program/script: `C:\path\to\literature_bot\.venv\Scripts\python.exe`
- Add arguments: `main.py --config config.yml`
- Start in: `C:\path\to\literature_bot`

## テスト

```bash
pytest
```

テストではZotero APIを呼びません。不正JSON、Annotation検証、正規化、重複判定、dry-run保護を確認します。

## 出力先

- `data/candidates/`: PubMed候補と重複排除結果
- `data/annotations/`: Codexまたはmock注釈結果
- `data/reports/`: Markdownレポートとdry-run Zotero登録予定JSON
- `data/state.sqlite`: 状態管理SQLite

## トラブルシューティング

PubMedで失敗する場合:

- `.env` の `NCBI_EMAIL` を設定する
- `--max-results` を小さくする
- 一時的なAPI制限なら時間を置いて再実行する

Codex注釈で失敗する場合:

- まず `CODEX_BACKEND=mock` でdry-runする
- `codex_sdk` の場合は `codex_app_server` が import できるか確認する
- `openai_responses` の場合は `OPENAI_API_KEY` とモデル利用権限を確認する

Zotero登録で失敗する場合:

- `ZOTERO_API_KEY` の権限を確認する
- `library_type`、`library_id`、`collection_key` を確認する
- dry-runの `zotero_dry_run_*.json` を見て登録予定内容を確認する

重複排除が想定と違う場合:

- DOI、PMID、arXiv ID、正規化タイトルの順に判定します
- dry-runでは `seen_papers` を更新しないため、通常実行後の挙動と異なります

## 参考リンク

- OpenAI Codex SDK: https://developers.openai.com/codex/sdk
- OpenAI code generation guide: https://developers.openai.com/api/docs/guides/code-generation
- NCBI E-utilities: https://www.ncbi.nlm.nih.gov/books/NBK25501/
- Zotero Web API: https://www.zotero.org/support/dev/web_api/v3/start

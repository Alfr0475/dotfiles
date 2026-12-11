---
description: 「Claude 採用窓口」。X に流れた Claude 関連の日本語ポストを集め、自分の使い方に効くものを 1 日 10 枚ほどのカードにして Artifact に並べる。毎朝クラウドの定期タスクがこのファイルを読んで動く。採用窓口のカードの相談文（「Claude 採用窓口のカード #N について採用を相談したい」）を貼られたとき、「採用窓口を回して」「/claude-scout」でも使う。
---

X の Claude 関連ポストから「自分の使い方に効くもの」を選んでカードにする。**集めて並べるだけで、自動で適用はしない。**
採用するかは人がカードを見て決め、dotfiles の Claude Code で相談する。

設計の経緯は ideas-vault の `inbox/202612-Claude採用窓口.md`（このリポジトリの外）。

## このディレクトリのファイル

| ファイル | 役割 |
|---|---|
| `SKILL.md` | 手順（このファイル） |
| `config.json` | Artifact のタイトル・検索語・閾値・枚数。**閾値を変えるときはここを直して push する** |
| `collect.py` | 候補集めと足切り（LLM を使わない）。標準ライブラリだけの Python 3.9+ |
| `page.html` | Artifact のページ。開いたときに DB を読んでカードを描く。毎朝は出し直さない |

**IMPORTANT: dotfiles は public。** Artifact の slug・URL やカードの中身をこのディレクトリに書かない。
Artifact は `config.json` の `title` で探す。

## Artifact のツール（場所で名前が違う）

| すること | ローカル（Claude Code） | クラウド（定期タスク） |
|---|---|---|
| 自分の Artifact を探す | `mcp__claude-artifacts__list_artifacts`（`query` にタイトル） | `Artifact`（`action: "list"`）。結果の `(mine …)` だけを見る |
| 新しく公開する | `mcp__claude-artifacts__publish_files` / `publish_version` | `Artifact` の公開 |
| DB を読む | `db_get` / `db_query` | `ArtifactData`（`get` / `query`） |
| DB に書く | `db_write`（既存の文書には `ifVersion` が要る） | `ArtifactData`（`set` / `update` / `batch`） |

ツールの名前や引数が上と違っていたら、ToolSearch で `artifact` を探して合うものを使う。

## DB の形

| パス | 中身 |
|---|---|
| `meta/site` | `{ slug, title }`。ページが相談文に slug を入れるために読む |
| `meta/index` | `{ nextNo, posts: { "<ポストID>": { no, on } } }`。取り込み済みの一覧。カード本体を全件読まずに済ませるためのもの。引用先としてまとめたポストも入れる。`on` が 365 日より前のものは書くときに消す |
| `cards/<ポストID>` | カード 1 枚（下の「カードの書き方」） |
| `runs/<YYYY-MM-DD>` | `{ date, since, until, stats, shown, overflow, excluded }`。その朝の実行記録 |

カードの `status`（`未読` `読了` `検討` `採用` `見送り`）と `memo` はページで人が変える。**毎朝の処理では既存のカードを上書きしない。**

## 毎朝の実行

クラウドの定期タスクは「このファイルを読んで『毎朝の実行』のとおりに動く」とだけ頼まれる。
**リポジトリのファイルは変えない・コミットしない・push しない。** 状態はすべて Artifact の DB に書く。

1. **作業場所**：`W=$(mktemp -d)`。以降の一時ファイルはここに置く
2. **Artifact を探す**：自分の Artifact から、タイトルが `config.json` の `title` と一致するものを探す
   - 1 件：その slug を使う
   - 0 件：`page.html` を同じタイトルで公開し、DB を宣言する（`{"db":{"rules":[{"path":"","read":"view","write":"owner"}]}}`）。`meta/site` と、`meta/index`（`{nextNo:1, posts:{}}`）を書く
   - 2 件以上：何も書かずに止まり、見つかったタイトルと URL を報告する
3. **取り込み済みを書き出す**：`meta/index` を読み、`posts` のキーを 1 行 1 件で `$W/seen.txt` に書く
4. **足切り**：`python3 src/claude/skills/claude-scout/collect.py --seen $W/seen.txt --out $W/candidates.json --media-dir $W/media`
   - 3 分ほどかかる。標準エラーに件数の内訳が出る
   - 候補が 0 件なら、`runs/<今日>` だけ書いて報告して終わる
5. **判断の材料を読む**（自分の使い方）。全部は読まない
   - `src/claude/CLAUDE.md`
   - `src/claude/settings.json`
   - `src/claude/skills/*/SKILL.md` の先頭の `description` だけ（`head -5` など）
   - `ls src/claude/hooks src/claude/agents src/claude/mods`
6. **判定する**：`candidates.json` の候補を 1 件ずつ読む（下の「判定のしかた」）
   - 本文だけで分からないとき、または中身が画像（プロンプトや設定のスクショ）にありそうなときだけ、`photoFiles` の画像を Read で見る。引用先も同じ
   - `quotesCandidate` が true の組（候補どうしの引用）は 1 枚にまとめる。引用先が `meta/index` にある（`quoteSeen`）なら、そのカードの番号を `related` に入れる
7. **選ぶ**：除外しなかったものを、段階（1→3）の順、同じ段階の中は いいね＋ブックマーク の多い順に並べ、`config.json` の `maxCards` 枚まで。残りの数を `overflow` に、除外した数を `excluded` にする
8. **書く**（1 回の書き込みは 50 件まで）
   - `cards/<ポストID>`：新しいカード。`no` は `meta/index` の `nextNo` から順に振る。`status: "未読"`、`addedOn` は今日（JST）
   - `meta/index`：`nextNo` を進め、出したカードのポスト ID と、まとめた引用先のポスト ID を `posts` に足す。365 日より古いものを消す
   - `related` で古いカードを指したら、その古いカードの `related` にも新しい番号を足す（`update`）
   - `runs/<今日>`：`collect.py` が出した `since` `until` `stats` と、`shown` `overflow` `excluded`
9. **報告**：最後のメッセージを 1 行にする。例「本日 8 件をカードにしました（他に 5 件、除外 12 件）。<Artifact の URL>」。0 件なら「本日は該当なし」

## 判定のしかた

「**自分（このリポジトリの持ち主）の Claude の使い方に効くか**」で決める。反応の多さでは決めない。

| 段階 | `tier` | 基準 |
|---|---|---|
| すぐ使える | 1 | 今の設定（CLAUDE.md・settings・skills・hooks）に足す・直す形がはっきり見える。手順か設定値がポストに書いてある |
| 検討の価値あり | 2 | 使い方に関係するが、入れるかどうか考える必要がある。新機能・仕様変更で今の使い方に影響するものもここ |
| 参考 | 3 | 考え方としては役に立つが、すぐ変えることは無い |
| 除外 | — | Claude（AI）の話でない（人名・作品など）／ 一般ニュース・株価・資金調達・人事 ／ 感想だけ ／ 他社サービスの宣伝 ／ Claude Code や Claude アプリの使い方に関係しない用途紹介 ／ 炎上・苦情 |

- 自分の使い方の特徴：Claude Code を CLI とデスクトップアプリで使う。skills・hooks・サブエージェント・定期タスク・Artifact を自作している。dotfiles で設定を管理する。トークン（サブスクリプションの枠）を節約したい。日本語で使う
- **すでにやっていること**は 1 にしない（CLAUDE.md や skills に同じものがあれば 3 か除外）
- 迷ったら低い段階にする

## カードの書き方

```jsonc
{
  "no": 12, "tier": 1,
  "title": "…",            // 内容を一言で（30 字くらい）。ポストの煽り文句をそのまま使わない
  "author": { "name": "…", "screenName": "…" },
  "postedAt": "2026-12-10T21:03:00+09:00", "likes": 0, "bookmarks": 0,
  "url": "https://x.com/…/status/…", "quoteUrl": "https://x.com/…" /* 引用をまとめたときだけ */,
  "summary": "…",          // 何が書いてあるか 2〜3 文。日本語
  "findings": "…",         // 画像や引用先まで読んで分かったこと。本文だけで済むなら空
  "merits": ["…"],         // 自分の設定に入れたら何が良くなるか
  "demerits": ["…"],       // 具体的に：費用・トークン消費・既存の仕組み（名前を挙げる）との競合・個人情報の登録が要る など。無ければ []
  "decide": "…",           // 採用するなら人が決めること 1〜2 文（例：どの skill に足すか、常時か必要時か）
  "related": [3],          // 関連カードの番号。無ければ []
  "status": "未読", "addedOn": "2026-12-11"
}
```

- 「環境では未確認」「試してみないと分からない」のような当たり前の但し書きは書かない
- ポストの文をそのまま長く写さない。要約する

## 採用相談を受けたとき

相談文（「Claude 採用窓口のカード #N について採用を相談したい」で始まり、カード番号・ポスト ID・Artifact slug が付いている）を貼られたら、dotfiles のセッションとして普通に相談に乗る。

1. 元ポストのリンクが読めるなら読み、今の `src/claude/` と照らして具体案を出す。決めるのは人
2. 採用して dotfiles を変えたら、コミットのあと（push したならその URL、まだなら短い SHA とメッセージ）を、DB の `cards/<ポストID>` に書く：`status: "採用"`、`adoptedCommit`（`https://github.com/Alfr0475/dotfiles/commit/<SHA>`）、`adoptedNote`（変えたことを一言）
3. 採用しないと決まったら `status: "見送り"` にして、理由を `memo` に一言足す

## 判定を直すとき

ときどき DB の `cards` を `status` で見て、「段階 1 なのに見送り・未読のまま」「段階 3 なのに採用」が多ければ、上の「判定のしかた」を直す。
閾値や枚数は `config.json`。`runs` の `overflow` が毎日多いなら閾値を上げる。

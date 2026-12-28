# J:COM Router MCP

**J:COMのHUMAX HGJ310V4向けローカルMCP・CLI。** ルーターの状態、IP予約・ポート転送の設定状況を確認し、TCP/UDPポート転送の設定案を作れます。Studio Benjaminの非公式ツールです。

| MCPツール | 機能 |
|---|---|
| `list_router_operations` | 7カテゴリ・60の読み取り操作の一覧（ネット接続なし） |
| `read_router_configuration` | 操作を1件指定し、実機の状態・件数を匿名化して確認 |
| `prepare_router_change` | 2.1.5の常設転送・IP予約のリクエスト形式を実機の状態と照合（下書きのみ） |
| `preview_router_change` | IP予約・常設転送の差分、既存ルールとの重複、対象端末を実機と照合（変更なし） |
| `get_router_status` | 機種、WAN側IPv4の種別、設定の登録件数を取得 |
| `get_router_settings` | IP予約・ポート転送の有効状態、登録件数、上限を取得 |
| `audit_router_inventory` | 接続端末・IP予約・常設転送・UPnP転送を1件ずつ照合 |
| `get_router_capabilities` | 接続機器・Wi-Fi・メッシュ・回線・セキュリティ等の設定状況を要約 |
| `plan_port_forwarding` | 指定した外部・内部ポートとTCP/UDPで設定案を作成（接続不要） |

**既定は読み取り専用です。** 恒久的なポート転送、IP予約、Wi-Fi、管理アカウントなどの変更は[J:COM公式アプリ](https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06)で行います。

## インストール

Python 3.9以上。追加パッケージ不要です。

```sh
git clone https://github.com/studio-benjamin/jcom-router-mcp.git
cd jcom-router-mcp
python3 jcom_router.py plan --port 55000 --internal-port 55000 --protocol UDP
```

## MCP設定（実機の読み取り）

macOSのターミナルで以下を実行し、管理パスワードを非表示で入力します（キーチェーンアクセスでの登録も可能です）。

```sh
python3 jcom_router.py setup-keychain --account router-admin --service local-router
```
サービス名とアカウント名だけを下記に指定し、パスワードは設定ファイルに書きません。`192.168.1.1` は例です。OSのネットワーク設定で実機の管理アドレスを確認してください。

```json
{
  "mcpServers": {
    "jcom-router": {
      "command": "python3",
      "args": [
        "/absolute/path/to/jcom-router-mcp/jcom_router.py",
        "mcp", "--router", "192.168.1.1",
        "--keychain-account", "router-admin",
        "--keychain-service", "local-router"
      ]
    }
  }
}
```

接続方式はローカルstdioです。ルーターがHTTPSに非対応なら、信頼する自宅LANでのみ `--http` を追加してください（HTTPは通信を暗号化しません）。`mcp` の後ろの接続オプションを省けば、接続せず設定案だけを出せます。公開IP、MAC、認証情報は出力しません。

## CLIで管理項目を探して調べる

```sh
python3 jcom_router.py catalog --category wifi
python3 jcom_router.py get firewall_get --router 192.168.1.1
python3 jcom_router.py preview add_static_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --internal-port 55000 --protocol UDP
```

HGJ310V4（2.1.5）で応答を確認した60の読み取り操作を、システム・LAN/WAN・回線・Wi-Fi・転送ルール・セキュリティ・メディア/QoSの7カテゴリから呼べます。表示は真偽値・定型の状態・配列件数が中心です。自由入力された文字列・数値をそのまま返さず、認証や個人情報に関わる項目を除外します。個別ルールのポートや端末の照合は専用の一覧を使います。

`preview` は既存ルールが完全に一致する場合は `already_configured` を返します。IP予約未設定、対象端末が不明、MACの不一致、ポートの重複は警告します。**プレビュー自体では保存しません。**

## 常設設定のリクエスト下書き（検証中・送信不可）

`prepare` / `prepare_router_change` は `preview` に加え、ファームウェア2.1.5の管理画面で使われる書込形式、実LANサブネット、端末識別情報、同一IP・別IP予約の衝突、既存転送、登録上限を照合します。認識できない一覧形式やファームウェアは停止します。管理画面のリクエスト形式は確認済みですが、書込の実機成功は未検証です。**本機能は読み取りだけを実行し、設定変更を送信できません。**

```sh
python3 jcom_router.py prepare add_static_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --internal-port 55000 --protocol UDP
python3 jcom_router.py prepare reserve_ip --router 192.168.1.1 --target 192.168.1.20
```

- `request_draft_only`: 衝突等がない場合のリクエスト形式を表示。MAC、端末識別子、端末名は返しません。
- `already_configured`: すでに同じ設定があり、リクエスト下書きは作成しません。
- `review`: 照合できない設定・重複・上限などを検出し、リクエスト下書きは作成しません。

対応予定の追加操作は常設転送・IP予約の各作成から進めます。既存ルールの編集・削除、有効設定、Wi-Fi、管理アカウントなどの実機書込は未対応です。ファームウェアの変更で仕様が異なる可能性があります。

## 接続端末とポートをまとめて確認

実機接続を設定したMCPで「IP予約された端末と、その端末へのポート転送を一覧にして」と依頼すると、`audit_router_inventory` が接続状況・IP予約・常設／UPnP転送を照合します。ルールは外部／内部ポート、プロトコル、有効状態を確認できます。**これはルーター設定の確認であり、インターネットからの到達性テストではありません。**

既定は匿名の端末ラベルです。端末を識別したいときだけ `include_local_details: true` にするとLAN内IPv4と端末名を返します（接続中のMCPクライアントに共有されます）。MAC・全体の公開IP・認証情報は返しません。取得できない一覧があれば `unavailable_tables` に明示します。

## 試験機能：この端末への期限付きポート転送

既にUPnPが有効で期限付きルールをサポートする機器に限り、実機MCPの起動引数に `--enable-temporary-forwarding` を追加すると、`apply_temporary_port_forward` と `remove_own_port_forward` を明示的に使えます。自分が管理するLANでのみ利用してください。

- 開くのは1ルールずつ、MCPが動く端末宛てのみです。1024〜65535のポートとTCP/UDPの片方、60〜3600秒の有効期間を指定。既存ルールの上書き、人の端末への転送、UPnPの有効化、DMZ・WAN管理・ファイアウォールの変更は行いません。
- 追加直後に有効期間を読み直し、期限付きにならなければ削除して停止します。HGJ310V4の検証機（2.1.5）では**期限付きとして維持できず、取り消しを確認済み**です。恒久的な転送とIP予約はJ:COM公式アプリで設定してください。
- インターネットに公開してよいサービスだけを選び、所有者の明示承認を受けてください。管理者のID・パスワードそのものを書き換える機能はありません。

## CLIで実機を診断

```sh
python3 jcom_router.py status --router 192.168.1.1
```

管理者名とパスワードはターミナルで入力します。パスワードは非表示です。対応対象はHGJ310V4のみです。ファームウェアの違いによっては実機を読み取れない場合があります。

ライセンス: MIT

## 実装範囲

- 読み取りと差分確認はCLI・MCPから実行できます。
- 書き込み済み機能は、対応機での期限付きUPnP転送の追加・ツール自身が作成したルールの削除に限定しています。
- HGJ310V4の公式アプリが扱う常設転送・DHCP予約・SSID/パスワード・端末制限などは、公開された書き込みAPIの仕様と変更後の読み戻しを確認できた範囲から追加します。初期化・ファームウェア・契約やJ:COMアカウントの操作はこのバージョンにありません。
- [J:COM公式機種ガイド](https://cs.myjcom.jp/1626_000/articles/jcom-net/高機能wi-fiモデム仕様humax-hgj310v4/6790bebcad2e841b2e3359df)が案内する設定経路は公式アプリです。このツールのローカル診断は非公式で、ファームウェア差異があります。

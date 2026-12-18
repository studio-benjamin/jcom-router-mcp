# J:COM Router MCP

**J:COMのHUMAX HGJ310V4向けローカルMCP・CLI。** ルーターの状態、IP予約・ポート転送の設定状況を確認し、TCP/UDPポート転送の設定案を作れます。Studio Benjaminの非公式ツールです。

| MCPツール | 機能 |
|---|---|
| `get_router_status` | 機種、WAN側IPv4の種別、設定の登録件数を取得 |
| `get_router_settings` | IP予約・ポート転送の有効状態、登録件数、上限を取得 |
| `plan_port_forwarding` | 指定した外部・内部ポートとTCP/UDPで設定案を作成（接続不要） |

**実機の設定変更は行いません。** 設定の追加・更新・削除は[J:COM公式アプリ](https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06)で行います。

## インストール

Python 3.9以上。追加パッケージ不要です。

```sh
git clone https://github.com/studio-benjamin/jcom-router-mcp.git
cd jcom-router-mcp
python3 jcom_router.py plan --port 55000 --internal-port 55000 --protocol UDP
```

## MCP設定（実機の読み取り）

macOSの「キーチェーンアクセス」で、ご自身のルーター用のパスワード項目を作ります。サービス名とアカウント名だけを下記に指定し、パスワードは設定ファイルに書きません。`192.168.1.1` は例です。OSのネットワーク設定で実機の管理アドレスを確認してください。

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

## CLIで実機を診断

```sh
python3 jcom_router.py status --router 192.168.1.1
```

管理者名とパスワードはターミナルで入力します。パスワードは非表示です。対応対象はHGJ310V4のみです。ファームウェアの違いによっては実機を読み取れない場合があります。

ライセンス: MIT

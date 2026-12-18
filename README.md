# J:COMルーター診断・Remio設定ガイド MCP / CLI

J:COMのHUMAX HGJ310V4で、Remioの直接接続に必要な条件を確認し、ポート転送の手順を出す**非公式のローカルツール**です。Studio Benjamin製。J:COM・HUMAX・Remioとは提携していません。

## まずは接続せずに試す

Python 3.9以上。追加パッケージ不要です。

```sh
git clone https://github.com/studio-benjamin/jcom-router-mcp.git
cd jcom-router-mcp
python3 jcom_router.py plan
```

MCPでも「Remioを外から直接つなぐ手順を出して」と依頼できます。**MCPは手順生成のみ**で、管理画面への接続・認証・設定変更を行いません。

## ルーターを読み取り診断する

自宅LAN内の端末から、OSのネットワーク設定に表示される「ルーター」のIPv4を指定します。以下は例です。

```sh
python3 jcom_router.py status --router 192.168.1.1 --http
```

- `--http` はHTTPSが使えない機種で、自分が管理する信頼できるLAN内だけで使ってください。HTTPは通信を暗号化しません。HTTPSを使える場合はこのオプションを外します（証明書検証は無効化しません）。
- 管理者名と管理パスワードはターミナルで入力します。パスワードは非表示で、コマンド引数・設定ファイル・MCPには渡しません。
- HGJ310V4の機種名、WAN側IPv4の種別、転送ルール件数、IP予約件数だけ表示します。IP・MAC・認証情報は出力しません。設定の変更・再起動は行いません。転送先の外部到達性までは判定しません。
- 対応対象はHGJ310V4のみ。ファームウェアによっては診断できない場合があります。他機種の動作は未確認です。

## MCP設定例

`/absolute/path/to` はクローンしたフォルダの絶対パスに変えてください。接続方式はローカルstdioです。

```json
{
  "mcpServers": {
    "jcom-router": {
      "command": "python3",
      "args": ["/absolute/path/to/jcom-router-mcp/jcom_router.py", "mcp"]
    }
  }
}
```

Codexの設定例：

```toml
[mcp_servers.jcom-router]
command = "python3"
args = ["/absolute/path/to/jcom-router-mcp/jcom_router.py", "mcp"]
```

## 実際のポート転送

J:COMメッシュWi-Fiアプリで、対象端末のIP予約後にUDPポート1件を追加します。初回のIP予約で機器が再起動する場合があります。Remioの接続元でも同じポートを指定し、Wi-Fiを切ったスマートフォンから再接続して「直接」を確認してください。このツールはポート開放、遠隔管理の有効化、ファイアウォール解除を**自動実行しません**。

- [J:COM公式：IP予約・ポートフォワーディング](https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06)
- [Remio公式：ポート転送](https://remio.net/ja/docs/port-forwarding)

ライセンス: MIT

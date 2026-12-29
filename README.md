# J:COM Router MCP

**J:COMのHUMAX HGJ310V4向けローカルMCP・CLI。** ルーターの状態、IP予約・ポート転送の設定状況を確認し、TCP/UDPポート転送の設定案を作れます。Studio Benjaminの非公式ツールです。

| MCPツール | 機能 |
|---|---|
| `get_router_coverage` | 管理画面別・API関数別の対応状況を確認（接続不要） |
| `read_router_screen` | 画面別に状態を要約。保護者向けレポートは種類・期間を指定可能 |
| `apply_existing_change` | 実験用の起動オプション指定時のみ。承認済みの差分1件を再照合し送信（実機書込未検証） |
| `preview_existing_rule` | 常設転送・IP予約の編集や削除の差分確認（送信不可） |
| `read_docsis_signal` | 上下りチャネルの信号レベル、下りSNR・エラー件数、接続手順、初期周波数 |
| `read_mta_status` | 電話回線ごとの受話器状態と起動手順 |
| `preview_router_setting` | LAN側IPv6・DHCP・疎通診断・ネットワーク詳細・DMZ・動的DNS・日時・ログ抽出・手動ファームウェア更新・設定復元・OpenVPN設定・設定バックアップ・ログ・保護者向けレポートの保存・USB取り外し・共有用とVPN用の利用者追加・削除・匿名共有切替・DLNA共有切替と再スキャン・ゲストWi-Fiの切替と削除・WPSボタン・無線詳細・Wi-Fi停止予定の追加と編集・Wi-Fi再起動・無線設定の初期化・動作モード切替・WAN接続・切断・ブリッジ切替・本体再起動・工場出荷時への初期化・チャネル測定・ファームウェアの更新確認と自動更新設定・ファイアウォール設定とIPv4ルール削除・IPフィルター・ALG・ポートトリガー・保護者制限・端末名・端末ルール・起動要求・初期周波数・再起動予定・UPnPの差分確認（送信不可） |
| `list_router_time_zones` | 2.1.5のタイムゾーン番号・代表都市・夏時間対応を検索（ネット接続なし） |
| `list_router_operations` | 7カテゴリ・実機応答確認済み60件と実験的な追加照会25件の一覧（ネット接続なし） |
| `read_router_configuration` | 操作を1件指定し、実機の状態・件数を匿名化して確認 |
| `prepare_router_change` | 2.1.5の常設転送・IP予約のリクエスト形式を実機の状態と照合（下書きのみ） |
| `apply_router_creation` | 実験用の起動オプション指定時のみ。明示承認でIP予約または常設転送を1件追加（実機書込未検証） |
| `preview_router_change` | IP予約・常設転送の差分、既存ルールとの重複、対象端末を実機と照合（変更なし） |
| `get_router_status` | 機種、WAN側IPv4の種別、設定の登録件数を取得 |
| `get_router_settings` | IP予約・ポート転送の有効状態、登録件数、上限を取得 |
| `preview_upnp_change` | 期限付きUPnP転送の追加・削除の差分を照会。変更許可時は60秒間有効な使い切りIDを発行 |
| `read_upnp_mapping` | 外部ポートとプロトコルでUPnP転送の有効状態・期限を照会 |
| `audit_router_inventory` | 接続端末・IP予約・常設転送・UPnP転送を1件ずつ照合 |
| `get_router_capabilities` | 接続機器・Wi-Fi・メッシュ・回線・セキュリティ等の設定状況を要約 |
| `plan_port_forwarding` | 常設転送の単一ポート・範囲・定義済みサービスの設定案を作成（接続不要） |

**既定は読み取り専用です。** 通常の設定変更には[J:COM公式アプリ](https://cs.myjcom.jp/1627_234/articles/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi/%E3%83%A1%E3%83%83%E3%82%B7%E3%83%A5wi-fi%E3%82%A2%E3%83%97%E3%83%AA%E3%81%94%E5%88%A9%E7%94%A8%E3%82%AC%E3%82%A4%E3%83%89/6790bf1a63f0175c4c0eda06)を利用してください。

ログイン応答に `readOnly` がある場合、真偽値の `false` のときだけ設定変更に進みます。項目がない機器では既存の承認条件を使います。プレビュー後に再ログインする操作では、承認時にも権限を確認します。認証応答にエラーが含まれる場合は中止します。

MCPの入力とルーターのJSON応答で、同じオブジェクト内のキーが重複している場合や、数値が無限大・NaNになる場合は処理を中止します。256 KiBを超えるルーターのJSON応答も拒否します。設定送信後に結果を確認できない場合は再送せず、管理画面で状態を確認してください。

## インストール

Python 3.9以上。追加パッケージ不要です。

```sh
git clone https://github.com/studio-benjamin/jcom-router-mcp.git
cd jcom-router-mcp
python3 jcom_router.py plan --port 55000 --internal-port 55000 --protocol UDP
```

### 接続せずに常設転送の範囲を確認する

CLI の `plan` と MCP の `plan_port_forwarding` は認証不要です。定義済みサービスを選ぶ場合は、ポート番号やプロトコルを手入力せずに指定します。

| 例 | CLI（`python3 jcom_router.py` に続けて指定） | MCPの引数 |
|---|---|---|
| 定義済みのHTTPS | `plan --service-preset HTTPS` | `{"service_preset":"HTTPS"}` |
| 11ポートをTCPとUDPの両方で使用 | `plan --port 55000 --external-port-end 55010 --protocol TCP/UDP` | `{"port":55000,"external_port_end":55010,"protocol":"TCP/UDP"}` |

`port_count` は両端を含む番号の数です。範囲では内外の開始番号を揃えます。単一ポートなら `--internal-port`（MCP の `internal_port`）で転送先の番号を変えられます。設定案では既存ルールとの競合や予約状態を確認しないため、`conflicts_checked` は常に `false` です。実機の設定と照合するには `preview_router_change` の `add_static_forward` を使用します。期限付きUPnPは引き続き単一ポートでTCPかUDPの片方だけに対応します。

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

HGJ310V4（2.1.5）で応答を確認した60の読み取り操作を、システム・LAN/WAN・回線・Wi-Fi・転送ルール・セキュリティ・メディア/QoSの7カテゴリから呼べます。表示は真偽値・定型の状態・配列件数が中心です。自由入力された文字列・数値をそのまま返さず、認証や個人情報に関わる項目を除外します。汎用の要約では、端末名などが項目名になる場合に備え、既知の項目名だけを表示します。認証関連などの除外対象を除き、未対応の項目は各階層の `omitted_field_count` に件数だけを表示します。エラーを含む応答の `format_unavailable` は状態不明を表します。個別ルールのポートや端末の照合は専用の一覧を使います。

`preview` は既存ルールが完全に一致する場合は `already_configured` を返します。常設転送の追加・有効化・編集では、接続端末と有効なIP予約のIP、端末ID、MACアドレスがすべて一致し、各一覧で一意であることを確認します。予約の端末IDが欠けている場合や切断中の重複記録がある場合は送信しません。転送の停止・削除にこの照合は不要です。ポートの重複も確認します。**プレビュー自体では保存しません。**

### 管理画面の表示言語（実験機能・実機応答と書き込みは未検証）

ログイン中のアカウントに限り、表示言語を照会し、日本語（`ja`）と英語（`en`）の切替をプレビューできます。

```sh
python3 jcom_router.py get language_get --router 192.168.1.1
python3 jcom_router.py preview-setting set_admin_language --language ja --router 192.168.1.1
```

MCPでは `read_router_configuration` に `{"operation":"language_get"}`、`preview_router_setting` に `{"kind":"set_admin_language","language":"ja"}` を渡します。ユーザー名やIDは指定できません。照会先には認証時のログイン名を使用します。安全にURLの1区間として扱えない名前や、表示言語が不明な場合は変更しません。

既定はdry-runです。実験的変更のオプトインと明示承認後、同じアカウントと現在の言語を再照合し、PUTを1回だけ送って表示言語を読み戻します。結果不明時は再送しません。画面への反映にはブラウザの再読み込みが必要な場合があります。

### 個別指定で使える追加照会（実験機能・実機応答未確認）

HGJ310V4 2.1.5の共通画面コードで、次のGETの送信先と呼び出し元を確認しました。他機種向けの共通処理も含まれるため、この機種での利用可否やメニュー表示は未確認です。通常の診断や画面照会では自動取得しません。

| カテゴリ | 操作名と照会対象 |
|---|---|
| system | `powersave_mode_get` 省電力、`eco_get` エコ設定、`privacy_policy_get` プライバシーポリシー設定 |
| network | `wan_connection_type_detect` WAN接続方式の検出、`xpon_get` xPON、`gpon_get` GPON、`gpon_gem_get` GPONのGEM情報 |
| wifi | `deactivation_get` 無線停止設定、`webaccess_get` 無線側Webアクセス、`easymesh_get` EasyMesh |
| rules | `staticroute_list` IPv4静的経路、`staticroute_ipv6_list` IPv6静的経路 |
| security | `user_list` 共有用またはVPN用の利用者件数、`access_control_ipv4_get` IPv4アクセス制御、`access_control_ipv6_get` IPv6アクセス制御 |
| media_qos | `ftp_get` FTP、`samba_get` Samba、`dlna_get` DLNA、`webdav_get` WebDAV、`torrent_get` Torrent、`timemachine_get` Time Machine |

例としてCLIでは `python3 jcom_router.py get staticroute_list --router 192.168.1.1`、MCPでは `read_router_configuration` に `{"operation":"staticroute_list"}` を指定します。認証・機種・バージョンの確認後、選択した照会を1回だけ実行します。

`catalog` と `list_router_operations` の `status` は、実機応答を確認した項目が `read`、追加照会が `experimental_read` です。追加照会は応答に含まれる真偽値の `active`、対象に応じてルール件数と有効件数、一意に確認できたルール番号（`rule_ids`）を返します。経路、端末、共有フォルダー、アカウントの内容は表示しません。`unavailable` は取得失敗または未対応の応答形式を示します。無効や0件とは判断できません。

WAN接続方式の検出は回線側に通信が発生する可能性があります。応答に `connectionType` があれば `dynamic` または `static` のみ表示します。光回線用の共通処理はこの機種での対応が不明です。`status` は `connected`、`disconnected`、`up`、`down` のみ、GEMの一覧応答は件数のみ表示します。プライバシーポリシー設定は真偽値の `active` だけを返し、同意の有無は判定しません。これらの応答形式はモックでのみ検証しています。

共有用・VPN用の利用者件数はHTTPSでのみ照会できます。CLIでは `get user_list --account-type mediashare` と接続先を指定します。MCPでは `read_router_configuration` に `{"operation":"user_list","account_type":"mediashare"}` を渡します。VPN用は `mediashare` を `vpn` に置き換えます。1回の照会は1種別のみです。

共通コードで利用者種別と一覧の処理を確認しました。管理用アカウントの一覧は対象外です。名前やID、認証情報は返しません。`settings.account_count` は登録件数です。空の配列は0件、番号の重複や想定外の応答は `unavailable` として扱います。実機応答は未確認です。

以下は2.1.5の画面コードでGETのパスと引数を確認した実験的な照会です。実機が受け付ける値と応答形式は未検証です。HTTPSで、管理画面の通信で確認した値だけをCLIまたはMCPサーバーの環境変数に設定してください。既定値はありません。入力制限はクライアント側の安全策です。

| CLIの `get` / MCPの `read_router_configuration` の操作名 | 必要な環境変数 | 返す情報 |
|---|---|---|
| `log_get_type` | `JCOM_UI_LOG_NAME`（英字で始まる半角英数字・ハイフン・下線の計32文字以内。分類番号は不可） | `log` 配列の件数と重要度別の内訳 |
| `legaldoc_privacy_get` | `JCOM_UI_COUNTRY_CODE`（半角英字2〜3文字） | プライバシー文書照会のJSONの最上位項目数 |
| `legaldoc_terms_get` | `JCOM_UI_COUNTRY_CODE`（半角英字2〜3文字） | 利用規約照会のJSONの最上位項目数 |

MCPには操作名だけを渡します。指定値の推測や自動照会はしません。本文やログ内容は返しません。項目数は文書取得の成功や同意を示しません。形式が合わない場合の `unavailable` は0件を意味しません。

### 共有用・VPN用の利用者を1件追加（実験機能・実機書込未検証）

**新しい利用者が共有データやVPNにアクセスできる可能性があります。** 管理画面で権限と公開範囲を確認してください。管理用アカウントの作成は対象外です。

| 操作名 | 起動時に所有者がローカルで指定する利用者名 | macOSキーチェーンのサービス名 |
|---|---|---|
| `create_mediashare_user` | `JCOM_CREATE_MEDIASHARE_USER` | `jcom-router-new-mediashare` |
| `create_vpn_user` | `JCOM_CREATE_VPN_USER` | `jcom-router-new-vpn` |

キーチェーンのアカウント名には追加する利用者名を指定し、専用パスワードを所有者が登録します。利用者名は上表の環境変数で当該プロセスだけに渡してください。パスワードは環境変数やコマンド引数、チャットに書かないでください。ツール側では利用者名は先頭が英数字の半角英数字・ピリオド・ハイフン・下線の1〜32文字、パスワードは前後に空白のない表示可能な12〜128文字に制限します。管理用パスワードの流用、予約名、既存名との大文字小文字を区別しない重複を拒否します。

既定はdry-runです。CLIの `preview-setting` またはMCPの `preview_router_setting` には操作名だけを指定します。MCPではプレビューから `--enable-device-action` で該当操作を指定します。HTTPS専用です。送信には `--enable-experimental-changes` と該当操作の `--enable-device-action` が必要です。CLIでは `apply-setting` に `--confirm` と端末での `APPLY` 入力、MCPでは所有者が個別に承認した後に `apply_existing_change` へ30秒以内の使い切りIDと `confirm=true` を指定します。

機器・管理者・登録一覧とキーチェーンの内容を再照合し、起動ごとに最大1回POSTします。登録一覧に対象だけが増えた場合でも、パスワードやログイン可否は未検証です。応答不明時は再送しません。機種対応と入力可能な文字の範囲は実機未確認です。

### 共有用・VPN用の利用者を1件削除（実験機能・実機書込未検証）

**利用者の削除は接続やファイル転送を中断し、取り消せない可能性があります。** 管理画面で対象の種別と名前を照合し、利用を終了してください。管理画面へのログイン用アカウントは対象外です。

| 操作名 | 所有者が起動時にローカルで設定する環境変数 |
|---|---|
| `delete_mediashare_user` | `JCOM_DELETE_MEDIASHARE_USER` に共有用の利用者名 |
| `delete_vpn_user` | `JCOM_DELETE_VPN_USER` にVPN用の利用者名 |

対象名は当該プロセスだけに渡し、チャット、シェル履歴や共有設定には残さないでください。パスワードは不要です。MCPのツール引数から名前やIDは指定できません。CLIの `preview-setting` またはMCPの `preview_router_setting` には操作名だけを指定します。MCPではプレビュー時も起動引数 `--enable-device-action` で該当操作を指定します。

HTTPS専用、既定はdry-runです。登録名の完全一致が1件だけで、一覧の名前と番号に重複がない場合に限ります。未知の項目、ID 0、匿名用・管理用の予約名、ログイン中の管理者と同じ名前は拒否します。初回照合時の機器・管理者・利用者番号を固定し、プレビューでは種別と件数の変化だけを返します。

送信には `--enable-experimental-changes` と該当操作の `--enable-device-action` が必要です。CLIでは `apply-setting` の起動時にも対象を指定し、`--confirm` と端末での `APPLY` 入力が必要です。MCPでは所有者の個別承認後に `apply_existing_change` へ30秒以内の使い切りIDと `confirm=true` を渡します。一覧全体を再照合し、対象のDELETEを起動ごとに最大1回送信します。読み戻しで対象だけが消えたことを確認できない場合は再送せず、管理画面で確認してください。

### USB機器の取り外し要求（実験機能・実機書込未検証）

**共有・バックアップを含めて全端末で利用を終了し、管理画面で対象を照合してください。** 書き込み中の取り外しはデータ損失につながります。共通コードにある送信形式を使います。HGJ310V4での取り外し対応は未確認です。

`usb_get` は機器数と重複のない整数の機器番号（0〜65535）だけを返します。機器名と共有先は表示しません。対応する一覧形式を確認できない場合は `format_unavailable` となります。以下は照会とプレビューだけの例です。番号は管理画面と照合した値を使ってください。

```sh
python3 jcom_router.py get usb_get --router 192.168.1.1
python3 jcom_router.py preview-setting eject_usb --router 192.168.1.1 --usb-id 0
```

MCPは `preview_router_setting` に `kind=eject_usb` と `usb_id` を指定します。既定はdry-runです。送信にはHTTPS、`--enable-experimental-changes` と起動時の `--enable-device-action eject_usb` が必要です。CLIは `apply-setting` の `--confirm` と対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

承認後にルーター・利用者・USB一覧を再照合し、機器番号と読み直した名前で1台分のPOSTを1回だけ送ります。使用中・取り外し中の表示がある場合は送信しません。表示がない場合も利用終了は保証できません。`usb_removal_observed` は応答があり、読み戻した一覧から対象だけが消えたことを示します。物理的に抜いてよいかは管理画面で確認してください。応答不明や他の機器の変化があれば再送しません。

### 既存の匿名共有の切替（実験機能・実機書込未検証）

**有効化すると、認証なしでファイルを閲覧・変更できる可能性があります。** 公開範囲、共有先、接続設定は管理画面で確認してください。Torrentは外部との通信や再配布が始まる可能性があります。無効化の前にファイル転送やバックアップを終了してください。

| 状態照会 | 有効化 | 無効化 |
|---|---|---|
| `ftp_get` | `enable_anonymous_ftp` | `disable_anonymous_ftp` |
| `samba_get` | `enable_anonymous_samba` | `disable_anonymous_samba` |
| `webdav_get` | `enable_anonymous_webdav` | `disable_anonymous_webdav` |
| `torrent_get` | `enable_anonymous_torrent` | `disable_anonymous_torrent` |
| `timemachine_get` | `enable_anonymous_timemachine` | `disable_anonymous_timemachine` |

共通画面コードの送信形式に一致し、既存アカウントが `Anonymous` でパスワードが空文字の場合だけ対応します。機種対応と実際の応答形式は未確認です。認証付き設定、未知の項目、共有先の新規指定は拒否します。パスやURL、アカウント情報は表示しません。

CLIの `preview-setting` またはMCPの `preview_router_setting` に操作名だけを指定します。既定はdry-runです。送信にはHTTPS、`--enable-experimental-changes`、`--enable-device-action` で該当操作の指定が必要です。CLIでは `apply-setting` と `--confirm`、端末での `APPLY` 入力、MCPでは個別承認後に `apply_existing_change` で30秒以内の使い切りIDと `confirm=true` が必要です。機器・利用者・設定全体を再照合し、有効状態だけを変更したフォームを1回PUTします。読み戻しが一致しても実際の公開範囲は確認できません。不一致や通信断で再送はしません。

### DLNA共有の切替と再スキャン（実験機能・実機書込未検証）

管理画面の共通コードで設定送信と再スキャンの形式を確認しました。HGJ310V4でのメニュー表示・API対応・応答形式は未確認です。`dlna_get` は有効状態を照会します。以下の操作は既定でdry-runです。

| 操作名 | 影響 |
|---|---|
| `enable_dlna` | 既存の共有先にあるメディアをLAN上の端末から閲覧できるようになる可能性があります。 |
| `disable_dlna` | メディアの配信を停止します。共有先やサーバー名は変更しません。 |
| `scan_dlna` | 有効な共有先の再スキャンを要求します。負荷が増え、新しいメディアが公開される可能性があります。自動で共有を有効化しません。 |

管理画面で共有範囲を確認してください。CLIの `preview-setting` またはMCPの `preview_router_setting` に操作名だけを指定します。サーバー名、スキャン間隔、空でない共有先一覧、有効状態の4項目を確認できた場合に限り、共有先の件数と有効状態を表示します。名前やパスは表示せず、任意の共有先を追加する引数もありません。

送信にはHTTPS、`--enable-experimental-changes`、起動時の `--enable-device-action` による該当操作の指定が必要です。CLIでは `apply-setting` で `--confirm` と対話入力 `APPLY`、MCPでは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。機器・利用者・共有設定を再照合し、切替なら有効状態だけを変更した設定全体をPUT、再スキャンなら空のJSONオブジェクトをPOSTします。送信と設定の読み戻しは各1回です。`dlna_scan_response_received` は応答と設定の一致を表し、再スキャンの開始・完了は未確認です。結果不明の場合は再送しません。

### 一覧からの1件削除（実験機能・実機書込未検証）

`catalog` と `list_router_operations` の `experimental_delete_kind` で照会操作と削除操作を対応付けています。管理画面で対象を特定できるときだけ使用してください。

| 照会操作 | 削除の `kind` | 影響 |
|---|---|---|
| `staticroute_list` | `delete_static_route_ipv4` | IPv4の経路が変わり、対象ネットワークへの接続が途切れる可能性 |
| `staticroute_ipv6_list` | `delete_static_route_ipv6` | IPv6の経路が変わり、対象ネットワークへの接続が途切れる可能性 |
| `access_control_ipv4_get` | `delete_access_control_ipv4` | IPv4の通信許可・遮断範囲が変化 |
| `access_control_ipv6_get` | `delete_access_control_ipv6` | IPv6の通信許可・遮断範囲が変化 |
| `parentalcontrol_rule_get` | `delete_parental_rule` | 対象端末の通信制限が解除される可能性。サイト・サービス・端末別のルール番号は使えません |
| `deactivation_get` | `delete_wifi_deactivation` | 登録した時刻にWi-Fiが停止しなくなる可能性 |

例としてCLIの `python3 jcom_router.py preview-setting delete_static_route_ipv4 --rule-id 7 --router 192.168.1.1`、MCPの `preview_router_setting` に `{"kind":"delete_static_route_ipv4","rule_id":7}` を指定すると差分だけを表示します。番号は例です。削除には実験的変更のオプトインと対象ごとの明示承認が必要です。

照会結果と削除プレビューの `rule_states` で、ルール番号（`rule_id`）ごとの有効状態（`active`）を確認できます。例えば一覧全体が無効でも、個別のルールには有効の設定が残っている場合があります。行に状態がない場合は `null` です。実際の通信可否は判断できません。

管理画面の一覧形式と全行の番号の一意性を確認できた場合だけ `rule_states` を返します。対象外の行を含め、エラーを示す行や `active` が真偽値以外の行がある場合は一覧全体を不明として扱い、削除を止めます。`error`・`errors`・`failure`・`errorCode` は値が空配列、false、0でもエラーを否定できないため、削除の判断に使いません。

Wi-Fi停止予定の削除は、例えばCLIの `preview-setting delete_wifi_deactivation --rule-id 7` に接続先を指定するか、MCPの `preview_router_setting` に `{"kind":"delete_wifi_deactivation","rule_id":7}` を渡して確認します。`before.rule` に対象の曜日・開始・終了・有効状態、`weekly_hours.before` と `weekly_hours.after` に削除前後の停止予定時間を表示します。ほかの有効な予定と重なる時間は削除後にも残ります。曜日や時刻を照合できない場合は、番号だけで削除しません。

静的経路（`staticroute_list`、`staticroute_ipv6_list`）とアクセス制御（`access_control_ipv4_get`、`access_control_ipv6_get`）は、削除前にルール番号だけで個別照会できます。

```sh
python3 jcom_router.py get staticroute_list --rule-id 7 --router 192.168.1.1
```

MCPでは `read_router_configuration` に `{"operation":"staticroute_list","rule_id":7}` を渡します。固定の一覧を1回取得し、手元で指定番号を照合します。他の行や宛先は表示しません。`settings.found=false` は該当なし、`found=true` で `active=null` は登録あり・有効状態不明です。一覧全体の有効状態が分かる場合は `table_active` に示します。番号の重複・欠落や取得失敗は `unavailable` です。これだけで経路の利用状況や実際の通信可否は判定できません。

静的経路は `list`、アクセス制御は対応するIPバージョンの `rules`、Wi-Fi停止予定と保護者設定の共通ルールは `rules` を照合します。件数だけを読み取れる別形式では削除できません。対象が見つからない場合、番号が重複する場合、承認後に一覧の内容が変わった場合は送信しません。送信はDELETEを1回だけ行い、残りの行と付随設定を読み戻します。不一致やタイムアウト時は自動再送しません。

## 管理画面から操作を探す

`get_router_coverage` に `{"screen":"all"}` を渡すと、[画面別対応表](screen_catalog.json)を取得できます。HGJ310V4 2.1.5の画面コードにある2つのメニュー定義をA・Bと呼び、管理者向けの表示候補を重複を除いて35画面に整理しました。実機での表示は動作モードや権限に依存します。

`python3 jcom_router.py coverage --screen GUESTWIRELESS` または `get_router_coverage` の `{"screen":"GUESTWIRELESS"}` で表示条件を確認できます。`menus` は権限一覧に `ADMIN` が含まれる定義です。`menu_conditions` は管理者以外に限定された定義も含み、各画面の `modes`（動作モード）と `roles`（権限）を示します。空の `modes` は画面単体で指定がないことを表します。親メニューのある画面は `parent` に親の識別名・動作モード・権限も表示します。親と画面それぞれにWAN種別の指定がある場合は、その階層に `wan_type` を表示します。実機での表示やAPIの実行権限は判定しません。

例えば `coverage --screen PORT_FORWARDING` ではAの親が `SERVICE`、Bの親が `ADVANCED` です。Bの親はルーター・ブリッジ両方に対応しますが、ポート転送画面の指定はルーターモード・IPv4です。Bの `RESERVED_IP` では親の `LAN` にIPv4指定があります。

| 画面 | 定義A | 定義B |
|---|---|---|
| ゲストWi-Fi | ルーター・ブリッジ | ルーターのみ |
| 初期スキャン | ADMINを含む | TECHNICIAN・ROOT・DEVELOPERのみ |
| ファームウェア更新・動作モード | ADMINを含む | DEVELOPERのみ |

CLIの `coverage --screen all` とMCPの `get_router_coverage` による `{"screen":"all"}` の結果には、[画面遷移の一覧](frontend_navigation.json)が `navigation` として含まれます。Aは画面32・親メニュー9・メニュー外2の計43定義、Bは画面27・親メニュー6・メニュー外2の計35定義です。メニュー外はログイン画面と未定義の経路からホームへの転送です。これらは追加の操作APIには数えません。

`parent_redirects` の `target_name` は親メニューを開いたときの遷移先名です。同じ親の子画面名と一致するときだけ `child_screen` に画面IDを示します。Aの `SECURITY`、`ADVANCED`、`TROUBLESHOOTING` とBの `SECURITY` は一致せず `null` です。実際の遷移は未確認です。

保存済みの画面コードを使う `verify_frontend.py` は、35画面の条件と管理者向け一覧に加えて、両メニューの経路定義78件（`ui_routes`）を照合します。

`read_router_screen` に例として `{"screen":"RESERVED_IP"}` を渡すと、予約・接続端末・LANの匿名化要約をまとめて取得します。取得できなかった操作は `unavailable` に出ます。32画面に42種類の確認済みGETを関連付けました。実験的な照会だけの3画面を含め、35画面すべてで関連情報の一部を照会できます。実機での動作や全設定項目への対応は未確認です。

画面別の照会方法は、接続不要の `python3 jcom_router.py coverage --reads` またはMCPの `get_router_coverage` に `{"reads":true}` を渡して調べます。`cli_options` はMCPの引数名とCLIオプションの対応です。例えばDMZの端末照合では `lan_ipv4` が `--target` に対応します。

1画面に絞るには `python3 jcom_router.py coverage --reads --screen DMZ` または `{"reads":true,"screen":"DMZ"}` を使います。`input_schema` は `read_router_screen` の該当画面の入力定義です。`oneOf` のうち1つだけを満たす必要があります。DMZの指定端末照合と現在の転送先照合は同時に指定できません。`remaining` には未対応の機能や実機確認が残る項目を示します。

実装済みの変更・操作を探すには、接続不要の `python3 jcom_router.py coverage --changes` またはMCPの `get_router_coverage` に `{"changes":true}` を使います。IP予約に絞る場合はCLIに `--screen RESERVED_IP` を加えるか、MCPに `{"changes":true,"screen":"RESERVED_IP"}` を渡します。`section`、`unverified_only` とは併用できません。

操作ごとの比較用MCP引数は、一覧の `kind`（UPnPは各行の `mcp_apply`）で検索できます。例えば `python3 jcom_router.py coverage --changes --kind set_dhcpv6_pool` または `get_router_coverage` の `{"changes":true,"kind":"set_dhcpv6_pool"}` で、該当行の `preview_input_schema` を確認します。共通の必須項目と `oneOf` 内のいずれか1組の条件が適用されます。この例では `kind` に加え、開始値 `start_byte` と終了値 `end_byte` の少なくとも一方を16進数2桁で指定します。検索は実機に接続せず、現在の設定との整合性は比較時に確認します。

- `groups` ごとにCLIとMCPの比較・実行方法、起動時の許可オプション（`opt_in`）を示します。期限付きUPnPを除く各行の `kind` は操作名です。`device_action` がある場合はその値を `--enable-device-action` にも指定します。個別の前提条件と実行時の明示承認が必要です。期限付きUPnPの追加・削除は各行の `cli_operation` にCLIの操作名、`mcp_apply` に専用ツール名を示します。
- 画面を絞らない場合は、設定や本体操作197件、既存ルール13件、新規予約・常設転送2件、期限付きUPnP操作2件の計214件です。このうち35画面への割り当てがない34件（`screens: []`）も含みます。画面未割当の件数は `without_screen` で確認できます。操作数とAPI関数の数は別集計です。実機での利用可否や現在の許可状態を示すものではありません。

未対応のAPIと[実装前の確認事項](unverified.json)は、CLIの `coverage --unverified-only` またはMCPの `get_router_coverage` に `{"unverified_only":true}` を指定して確認できます。ルーターへの接続は不要です。各行には分類、HTTPメソッド、関数名、未対応の理由（`reason`）があり、`counts` は絞り込み後の件数です。

未確認の各行の `frontend_arguments` は、保存済みの管理画面コードで内部処理からAPI関数へ渡す引数名を順に示します。通信オプションは除外しています。例えば `ssid_accesscontrol_active` では `interfaceId`、`ssid`、`activeData` を確認できますが、`activeData` の中身や機器が受理する値は未確認です。引数名をHTTP本文のキーとして使用しないでください。`null` はこの版のコードで直接の呼び出しを特定できなかったことを表します。

[`frontend_bindings`](frontend_bindings.json) はHTTP関数の呼び出し方を分岐ごとに示します。`url_arguments` はURLの組み立てに使う引数、`body_argument` は通常本文を渡す第3引数です。`empty_object` は空のオブジェクト、`null` は呼び出し元の引数名が不明な箇所です。引数の値や実際に送信される本文は確認できません。

管理パスワード画面はCLIの `coverage --screen CHANGE_PASSWORD --unverified-only`、MCPの `get_router_coverage` に `{"screen":"CHANGE_PASSWORD","unverified_only":true}` を指定してオフラインで確認できます。[`frontend_form`](frontend_forms.json) は画面が内部処理に渡すオブジェクトの項目名です。`fields` は常に組み立てる項目、`when_username_changes` は利用者名の変更時だけ加える項目です。`change_password` の `oldUserName` は後者です。利用者名の変更可否、実際の送信内容、機器の受理は未確認です。`user_validate` と `change_password` は実行できません。入力値や認証情報は不要です。

例えば `log_clear` はログ名の指定あり・なしでURLが分かれ、どちらも第3引数は空のオブジェクトです。`managed_sites_trust_computer_delete` は第3引数に `options` を渡しています。ログの消去範囲や対象端末のIDは未確認で、どちらも実行できません。

CLI の `coverage` と MCP の `get_router_coverage` が返す全API定義の [`mapped_ui_call_sites`](frontend_ui_calls.json) は、同じJSモジュールで画面メソッドに割り当てた処理を直接呼ぶ箇所の数です。実行回数や利用可否を表しません。

| 値 | 保存済みの2.1.5のコードから確認できた範囲 |
|---|---|
| 1以上 | 147件で直接呼び出しを確認。未確認APIでは本人確認 `user_validate` と管理者パスワード変更 `change_password` は各1か所 |
| 0 | `privacy_policy_get`、`privacy_policy_set`、`restartIfList`、`firewall_ipv4_rule_delete`、`ftp_get` は割り当てのみ確認 |
| `null` | 126件で画面メソッドへの割り当てを特定できません。未確認APIでは内部処理の有無を `frontend_arguments` で区別 |

[`direct_dispatch_sites`](frontend_dispatch.json) はVuexの `dispatch` にアクション定数を直接渡す箇所のうち、対象のAPI関数まで対応付けられた数です。保存済みのJS全体で26か所を調べ、4か所が `gateway.logout` に対応しました。残り22か所では、呼び出された処理が画面状態の更新を指示するだけで、API関数を直接呼んでいないことを確認しました。内訳は画面幅・端末種別・表示モードが8か所、ナビゲーション・サイドバー・ヘルプが7か所、読み込み・エラー表示が7か所です。引数なしのCLI `coverage` とMCP `get_router_coverage` の `dispatch_summary` で、全体の件数（`total_sites`）、API別（`api_sites`）、画面処理別（`state_commit_sites`）の内訳を確認できます。これらはコード上の箇所数で、実行回数やAPI定義数には加算しません。

`coverage --unverified-only` と `get_router_coverage` の `unverified_only: true` では、`evidence_counts` で未確認APIの調査状況を確認できます。分類や画面を絞ると集計も連動します。各定義を下表の上から最初に該当する行に1回だけ数えます。

| 項目 | 全体の件数 | 保存済みコードで確認できた範囲 |
|---|---:|---|
| `call_site` | 2 | 画面メソッドの呼び出しまたは直接のdispatch。本人確認と管理パスワード変更が該当 |
| `mapped_only` | 2 | 画面メソッドへの割り当てまで。プライバシーポリシーの設定と複数の無線帯域を指定する再起動が該当 |
| `store_only` | 58 | Vuexの内部処理からAPI関数への呼び出しまで |
| `wrapper_only` | 2 | API関数の定義まで。サービス制限の除外端末の追加と削除が該当 |

確認範囲を絞るには、CLI で `python3 jcom_router.py coverage --unverified-only --evidence call_site --screen all`、MCP で `get_router_coverage` に `{"unverified_only":true,"evidence":"call_site","screen":"all"}` を指定します。`evidence` には上表の項目を1つ指定します。`section` または `screen` と併用できます。絞り込みはAPI一覧と集計に適用し、画面ごとの残作業は該当APIが0件でも表示します。

この照合は保存したJSの特定の記法に限定しています。別ファイル、動的な呼び出し、別の記法は網羅しません。画面の表示条件、送信データの妥当性や機器の対応は別に確認が必要です。

オフライン検証の `http_sites` は保存済みJSで確認したHTTP呼び出し箇所数です。278定義のうちログ保存とログ消去にはログ名を指定する場合と省略する場合があるため、合計280か所です。`verified_read_paths` は実機応答を確認済みの固定読み取り60件について、関数名・GETメソッド・パスが [読み取り一覧](read_catalog.json) と一致した件数です。ログ消去の実行可否や実機での再検証を示す値ではありません。

`experimental_read_paths` は実験的な照会41件（GET 36件・照会用POST 5件）について、保存済みJSのHTTPメソッドと経路を照合した件数です。例えばSSID詳細は第1引数が帯域番号、第2引数がSSID番号であることを検査します。照合にはコード内の定数と検証用の経路定義を使い、実際のユーザー名やログ名は不要です。送信本文や実機の応答形式はこの検査では確認できません。

CLI・MCPのテストで組み立てた要求を調べるには、リポジトリ直下で `python3 verify_mock_routes.py /path/to/admin.js` を実行します。ソケット接続を止めてモックテストを実行し、`Router._request` のHTTPメソッドと経路を保存済みJSに照合します。固定経路を優先し、可変部分は空でない1区間として扱います。結果はAPI名で集計し、実際のURL・本文・認証情報は出力しません。

MCPの入力仕様も検査する場合は `uv run --no-project --with jsonschema python verify_mock_routes.py /path/to/admin.js --check-schemas` を実行します。開発用の `jsonschema` で各ツールの入力スキーマと、同じプロセス内で成功応答を返したモック呼び出しの引数を検査します。成功例のないツール（`missing_tools`）や入力仕様に合わない成功例（`invalid_tools`）があれば失敗します。引数の値は集計に含めません。すべての引数の組み合わせや実機での成功を保証する検査ではありません。

`observed_change_kinds` は承認後のモックで設定変更・追加・本体操作のHTTP要求まで確認できた操作名の数です。同じAPIを使う操作も区別し、設定197件・既存ルール13件・新規作成2件を対象にします。期限付きUPnPの2操作は別の通信方式なので含めません。CLI・MCPのどちらかで未観測の操作があれば、該当する入口の `missing_change_kinds` に表示して検査を失敗とします。未観測でも実装がないとは限りません。要求の組み立て以降に失敗した例も含むため、成功件数とは異なります。

期限付きUPnPは、CLI・MCPごとに承認した操作と一致するSOAP要求を `observed_upnp_actions` に列挙します。追加（`AddPortMapping`）か削除（`DeletePortMapping`）が `missing_upnp_actions` に残ると検査は失敗します。モックでXMLの項目と値、応答を失った場合も再送せず読み戻すことを検査します。実機書込は未検証です。

`body_checked` は、GETの本文がないこと、または管理画面のHTTP関数に第3引数として `{}` を明記したPOST・PUT・DELETEの本文が `{}` であることを検査したAPI定義数です。CLI・MCPで各138件が対象です。同じ定義の要求が複数回あれば毎回検査し、1回でも異なれば `body_mismatches` にAPI名を記録して失敗します。変数で渡す本文の項目や値、実機の受理はこの検査の対象外です。

`matched` は入口ごとに照合できた定義数です。`missing` はテストで要求を確認できなかった操作で、未実装とは限りません。CLI・MCPいずれかの確認漏れ、仕様未確認の操作への要求（`unverified`）、一意に照合できない要求（`unmatched`）があれば検査を失敗とします。認証処理も含む集計です。要求の組み立てまでを数えるため、全入力や応答処理の正しさ、実機動作の証明にはなりません。

開発時は手元に保存済みの2.1.5の管理画面JSを使い、`python3 verify_frontend.py /path/to/admin.js` で分類・HTTPメソッド・関数名と[未確認分の引数一覧](frontend_arguments.json)、HTTP関数への引数の渡し方、画面メソッドの呼び出し箇所数を照合できます。JSの実行やルーターとの通信は行いません。現行の記録は全278定義、未確認64件のうち62件に直接呼び出しがあり、`managed_services_trust_computer_add` と `managed_services_trust_computer_delete` の2件は呼び出し未特定です。圧縮形式が異なる版は照合に失敗することがあります。元のJSや実機の通信内容はリポジトリに含めないでください。

Wi-Fiに絞る場合はCLIで `coverage --unverified-only --section wifi`、MCPで `{"unverified_only":true,"section":"wifi"}` を指定します。分類の `section` と画面名の `screen` は同時に指定できません。未対応の関数名は操作の引数として実行できません。

画面別に残作業と未確認APIを調べるには、CLIで `python3 jcom_router.py coverage --screen PORT_FORWARDING --unverified-only`、MCPで `get_router_coverage` に `{"screen":"PORT_FORWARDING","unverified_only":true}` を指定します。ルーターへの通信はありません。

- `screens` の `remaining` は画面ごとの未対応操作と未検証事項です。例えば常設転送では転送機能全体の切替が残っており、`operations` で `portforwarding_active` の未確認事項を参照できます。個別ルールの切替とは別です。
- `candidate_screens` は対象画面のうち機能から関連付けた候補です。実際の呼び出し元を特定したことを意味しません。`mapped_ui_call_sites` は保存済みコード全体での直接呼び出し箇所数です。候補が0件でも、既存APIで未対応の操作や実機検証が残ることがあります。
- `screen` を `all` にすると35画面の残作業と未確認API全64件を表示します。複数画面に関連するAPIも1回だけ数えます。21件に関連画面の候補があり、残る43件は `candidate_screens: []` です。`without_screen` で画面未割当の件数を確認できます。

引数なしの `get_router_coverage` は[画面コード内のAPI関数](frontend_catalog.json)を一覧にします。`section` で対象を絞れます。278件の内訳は実機応答確認済みの読み取り60、実験的な読み取り41、認証処理3、実験的な新規追加13、実験的な既存設定変更70、実験的な操作27（OpenVPN設定保存、Wi-Fi復元要求、手動ファームウェア更新、設定復元、WANのブリッジ化・ルーター化、保護者向けレポート保存、設定バックアップ・ログ保存、USB取り外し、DLNA再スキャン、単一帯域の設定復元・Wi-Fi全体の初期化、WAN接続・切断、本体再起動・工場出荷時への初期化、Wi-Fi単一帯域・全帯域の再起動、端末起動要求・Ping開始と停止・経路診断・無線チャネル測定・ファームウェア更新確認・WPS受付開始と取消）、未確認64です。共通コードや別構成用の関数も含み得ます。未確認の関数名を指定して通信する仕組みはありません。

```sh
python3 jcom_router.py coverage --screen all
python3 jcom_router.py coverage --section service
python3 jcom_router.py screen RESERVED_IP --router 192.168.1.1
```

## アドレスを伏せた転送・予約一覧（実機表示未照合）

CLI の `get` と MCP の `read_router_configuration` は `settings.entries`、対象IPを指定しない画面照会は `panels` 内の各一覧の `entries` に行を返します。

| 画面 | 一覧 | 表示内容 |
|---|---|---|
| `PORT_FORWARDING` | `portforwarding_list` | 常設転送のプロトコル、外部・内部ポート範囲、個別と全体の有効状態 |
| `RESERVED_IP` | `reservedip_list` | 予約ごとのIP重複（`duplicate_ip`）とMAC重複（`duplicate_mac`） |
| `UPNP` | `upnp_portmapping_get` | UPnPのプロトコル、外部・内部ポート範囲、個別の有効状態 |

- `destination_group` は同じ一覧内で同じLAN側IPv4に同じ番号を付けます。例えば `[1,2,1]` なら1行目と3行目の宛先が同じです。別の一覧や再取得後の番号と照合しないでください。設定変更の引数には使えません。
- 常設転送とIP予約は全行のIDが一意な非負整数の場合だけ `rule_id` を表示します。`max_rules` は確認できた登録上限です。重複の有無を判定できない場合は `null` を返します。
- 行の `active` は個別設定です。常設転送の `enabled` は全体が無効なら `false` です。UPnPのマッピング一覧だけでは機能全体の状態が分からないため、個別に有効でも `enabled` は `null` です。外部からの到達性は検査しません。

## IPを指定した転送・予約の照会（実機未検証）

CLIでは `python3 jcom_router.py screen PORT_FORWARDING --router 192.168.1.1 --target 192.168.1.20`、MCPでは `read_router_screen` に `{"screen":"PORT_FORWARDING","lan_ipv4":"192.168.1.20"}` を渡します。アドレスは例です。対象を指定すると通常の一覧要約に代わり、`panels.target_summary` に指定IPの設定だけを返します。端末名、IP、MAC、ルール名は表示しません。

常設転送をポートで探すには、CLIで `python3 jcom_router.py screen PORT_FORWARDING --router 192.168.1.1 --port 443 --protocol TCP`、MCPで `read_router_screen` に `{"screen":"PORT_FORWARDING","port":443,"protocol":"TCP"}` を渡します。IP指定とは併用できません。`panels.rule_matches.matches` は無効な登録も含み、`matched_ranges` に一致した外部（`external`）・内部（`internal`）の区分を返します。空配列は該当なし、一覧や範囲を確認できない場合は `unavailable` に `portforwarding_list` が入ります。実際の通信可否は判定しません。

`PORT_FORWARDING` で対象IPを指定した場合だけ、端末一覧とIP予約も読み取り、`destination_binding` に照合結果を返します。
`matched` は接続端末と有効な予約のIP・端末ID・MACが一意に一致したことを示します。ポート競合や外部到達性、変更可否は別途確認が必要です。
端末が見つからない場合は `device_not_found`、未接続は `disconnected`、予約なしは `no_reservation`、予約全体または個別の無効は `reservation_inactive`、識別情報の不一致は `identity_mismatch`、重複は `ambiguous` です。
照合に必要な情報が取得できない場合は `unavailable` とし、取得済みの転送ルールは残します。

| 画面 | 確認できる内容 |
|---|---|
| `PORT_FORWARDING` | 常設転送の有効状態、該当件数、プロトコル、外部・内部ポート範囲 |
| `UPNP` | UPnPの有効状態、該当件数、一時転送のプロトコルとポート |
| `RESERVED_IP` | 予約機能とDHCPの有効状態、該当件数、接続状態、予約と接続端末のMAC・端末IDの一致 |

`matching_rows` は無効な行も含みます。機能が無効な場合、転送行の `enabled` は偽です。`null` は判定不能を表します。一覧が取得できない場合や対象を判別できない行がある場合は `unavailable` を確認してください。外部からの到達性は検査しません。

`RESERVED_IP` では、指定IPに予約された端末の現在地を `reserved_device_location`、指定IPで接続中の端末の予約先を `connected_device_reservation` で確認できます。端末IDとMACが両方の一覧で一意に一致し、接続中と確認できた場合に、指定IPと同じなら `same_ip`、異なれば `different_ip` を返します。重複や未接続などで照合できない場合は `null` です。相手側のIPは返しません。

例えば、現在のIPを指定して `matching_rows` が0でも、`connected_device_reservation` が `different_ip` なら、その端末の予約行は別のIPにあります。予約の有効状態や次回の割り当てはこの判定だけでは分かりません。照会による設定変更はありません。

## ホームの接続状態・使用率・稼働時間（実験機能・実機未検証）

CLIは `python3 jcom_router.py screen HOMEPAGE --router 192.168.1.1`、MCPは `read_router_screen` に `{"screen":"HOMEPAGE"}` を指定します。2.1.5では機器情報を再利用し、CPUとメモリをそれぞれ1回GETします。ホームでは物理インターフェースとOpenSyncも各1回GETします。

| `panels` の項目 | 内容 |
|---|---|
| `cpu_usage.used_percent` | 管理画面と同じく応答の先頭の使用率（%） |
| `memory_usage.used_percent` | 総容量に占める使用中の割合（%）。容量そのものは非表示 |
| `uptime_seconds` | 機器の稼働時間を秒に換算 |
| `physical_interfaces_get.lan` と `wan` | 応答順の物理リンク状態。接続中は `connected`、接続処理中は `connecting`、切断は `disconnected`。配列の順番と筐体のポート番号の対応は未確認 |
| `connectivity.usb_device_count` | USB接続台数。0台と不明（`null`）を区別 |
| `open_sync_get.ca_installed` | 管理画面のCAインストール表示。証明書の有効性は検証しません |
| `open_sync_get.version` | 数字2〜3区分のバージョンのみ表示。ビルド識別子などを含む場合は `null` |

個別に確認するときは CLI の `get` または MCP の `read_router_configuration` で `physical_interfaces_get`、`connectivity`、`open_sync_get` を指定します。物理リンクの状態だけでインターネットへの疎通は判断できません。物理リンク一覧の `[]` は空の配列、`null` は一覧または個別の状態が不明であることを示します。

読み取れない項目は `unavailable` に表示します。使用率は照会時点の値で、継続的な負荷や障害の有無は判定できません。

## 接続端末のネットワーク別集計

CLI の `get devices_list` と MCP の `read_router_configuration`（`operation=devices_list`）は `settings` に、ホーム画面は `panels.devices_list` に集計を返します。管理画面の区分を使い、取得した一覧をローカルで集計します。端末名やアドレス、先頭行の `sample_shape` は返しません。

- `count` は一覧の総行数です。`connected` は接続中、`disconnected` は切断済み、`unknown_status` は状態不明またはエラーの行数です。同一端末の重複は統合しません。
- `connected_by_network` は接続中の行だけを数えます。例えば `{"wired":2,"primary_2.4g":1,"guest_5g":3}` は有線2行、メイン2.4GHzが1行、ゲスト5GHzが3行です。帯域だけ確認できた場合は `unknown_5g` など、接続方式も不明な場合は `unknown` に数えます。
- 一覧を確認できない場合の `format_unavailable` と、空の一覧の `count=0` は区別してください。実機画面との集計結果の一致は未検証です。

## メッシュの接続先と電波強度（読み取り専用・実機表示未照合）

CLI の `get mesh_devices_list` と MCP の `read_router_configuration`（`operation=mesh_devices_list`）では `settings`、ホーム画面では `panels.mesh_devices_list` を確認します。端末名、IP、MACアドレスは返しません。

- `nodes` の番号0は親機、1以降は中継機です。番号は今回の応答内だけで有効です。`stations` は接続先を一意に確認できた端末です。ホーム画面で指定端末の一覧と詳細が一致し、メッシュ側でも特定できたときだけ `selected: true` を付けます。
- 中継機の `parent_node` は上流の機器番号、`hops_to_router` は親機までの区間数です。識別情報の重複、接続先の欠落、循環などで親機までたどれない中継機は両方を `null` とし、`unresolved_agents` に数えます。
- 指定端末を一意に照合できた場合、`selected_path` は親機から接続先までの番号を順に示します。`[0]` は親機に直接接続、`[0, 2, 1]` は中継機2を経由した中継機1への接続です。端末の接続先だけ分かり上流が不明なら `null`、端末を照合できなければ項目を省きます。
- 無線接続の端末と中継機は、応答に認証方式があれば `security_type` を返します。端末では帯域に対応する無線規格も `wireless_mode` で確認できます。未知の値は `null` です。認証なしを表す `NONE` とは区別してください。有線では両項目を省きます。
- 親機直結の端末、中継機経由の端末、中継機の各行に `uplink_rate` や `dnlink_rate` があれば、1〜65535の整数を元の単位で表示し、形式不明や0は `null` とします。単位と実機での表示は未照合です。通信速度の測定は行いません。
- `station_rows` はメッシュの端末行数で、全接続端末数とは異なる場合があります。重複や接続先不明の行は `unresolved_rows` に数えます。`format_unavailable` は一覧の形式を確認できなかったことを示します。
- 2.4GHzと5GHzは `rssi` が −55〜0 なら `very_good`、−75〜−56 なら `good`、−100〜−76 なら `weak` と表示します。`link_mbps` はリンク速度で、実効速度は測定しません。不明な値は `null` とし、有線では電波強度と `link_mbps` を省きます。

## 接続端末の照合と表示名（実験機能・実機未検証）

MCPの `read_router_screen` に `{"screen":"HOMEPAGE","lan_ipv4":"192.168.1.20"}` を指定すると、接続中の端末一覧と個別の応答を照合します。`panels.devices_getOne` は接続状態、表示名とIPv6情報の有無を返します。接続方式が取得できた場合は `network` を追加し、一覧と詳細の区分が一致しなければ `null` を返します。対象が一意に決まらない場合や詳細が一致しない場合は `unavailable` に表示します。IPv4を省略すると個別照会は行いません。

`preview_router_setting` の `rename_connected_device` は `lan_ipv4` と `device_name` を指定します。端末名は文字・数字・空白・下線・ドット・ハイフンで1〜32文字、先頭と末尾の空白は不可です。名前は結果に表示しませんが、シェル履歴やMCPクライアントに残り得るため、秘密情報は入力しないでください。

```sh
python3 jcom_router.py screen HOMEPAGE --router 192.168.1.1 --target 192.168.1.20
python3 jcom_router.py preview-setting rename_connected_device --router 192.168.1.1 --target 192.168.1.20 --device-name Office-PC
```

変更対象はルーター上の表示名だけです。同名の端末がある場合や、承認後に端末一覧・LAN設定が変わった場合は送信しません。承認後に新しい表示名と既存の端末種別を1回PUTし、一覧とLAN設定を再照合します。ほかの端末の接続状況が変わった場合も結果不明になり得ます。IP予約は変更しません。

## ファームウェアの状態と自動更新（実験機能・実機未検証）

`read_router_screen` に `{"screen":"FIRMWARE_UPDATE"}` を指定すると、`panels.firmware_get.auto_update` に自動更新の有効状態を表示し、照会用POSTで更新状況を1回確認します。`panels.upgrade_status` は0〜100を進捗値、負数をエラー、100を超える値を範囲外と表示します。100だけで更新成功は判定できません。状態を取得できない場合は `unavailable` に表示します。

ホームの更新通知だけを確認するには、CLIの `python3 jcom_router.py get about --router 192.168.1.1` またはMCPの `read_router_configuration` に `{"operation":"about"}` を指定します。2.1.5では `settings.update_badge` が `true` ならホームに「N」の表示あり、`false` なら表示なし、省略時は不明です。更新サーバーには問い合わせないため、表示なしでも最新版とは限りません。`hardware_version` は数字をドットで区切った2〜3要素のハードウェア版だけを表示します。両項目は `HOMEPAGE` と `FIRMWARE_UPDATE` の `panels.about` でも確認できます。

`panels.about.version` は現在のファームウェア版です。ビルド日時が年・月・日の形式（例 `2024-02-29`）またはその後に時分秒を続けた形式なら、日付だけを `build_date` に表示します。`panels.wan_get_one.connectivity` はWAN 0の接続状態（connected、connecting、disconnected）です。接続中でも更新サーバーへの到達性は分かりません。通常の画面照会では新版の有無を問い合わせません。

| `preview_router_setting` の kind | 承認後の処理 |
|---|---|
| `check_firmware_available` | 追加引数なし。プレビューと承認時にWAN 0の接続を確認し、接続済みの場合だけ新版の有無を1回問い合わせます。照会後に接続を確認できない場合は結果不明とし、候補版や更新の有無を表示しません。外部通信が発生する可能性があります。更新ありの場合だけ、数字3組をドットで区切った候補版を `available_version` に表示します。エラー応答や `update_available` が真偽値で確認できない場合は `firmware_check_uncertain` とし、再送しません |
| `set_firmware_auto_update` | `active` で自動更新を有効・無効にします。有効化後は将来の更新時に通信が切れる可能性があり、無効化するとセキュリティ修正が遅れる可能性があります |

以下は状態照会とプレビューです。新版の問い合わせ、自動更新設定の送信は行いません。ファームウェアのアップロード、更新開始、再起動はこれらの操作に含みません。

```sh
python3 jcom_router.py screen FIRMWARE_UPDATE --router 192.168.1.1
python3 jcom_router.py preview-setting check_firmware_available --router 192.168.1.1
python3 jcom_router.py preview-setting set_firmware_auto_update --router 192.168.1.1 --active on
```

### ファイルからの手動更新（実験機能・実機書込未検証）

**更新中の電源断や非対応ファイルで機器が起動しなくなる可能性があります。** 配布元が対象機器用と明示したファイルと、配布元が別途公表したSHA-256が両方ある場合に限ります。ファイルから自分で計算した値を照合元にしないでください。署名・互換性・更新後の接続は判定できません。電源、有線接続、現地での復旧手段を確認してください。

- CLIの `preview-setting install_firmware_file` またはMCPの起動時に所有者が `--firmware-file` と `--firmware-sha256` を指定します。HTTPS専用で、MCPは起動時に `--enable-device-action install_firmware_file` も必要です。ツール引数からファイルや照合値は指定できません。
- 実行ユーザー所有の空でない通常ファイル（.bin または .img、ツール上限128 MiB）を対象とし、シンボリックリンク、グループや他人が書き込めるファイル、`jcom-` で始まる保存名を拒否します。起動時、プレビュー時、送信直前の内容を照合します。
- 既定はプレビューのみです。適用には `--enable-experimental-changes` と `--enable-device-action install_firmware_file` が必要です。MCPの `preview_router_setting` に `kind=install_firmware_file` を渡し、所有者の個別承認後、30秒以内に `apply_existing_change` で `preview_id` と `confirm=true` を指定します。CLIの `apply-setting` ではファイルと照合値を再指定し、`--confirm` と端末での `APPLY` 入力が必要です。
- ファイルは起動ごとに最大1回送信します。`upgrade_response_received` は応答と同じ機器への到達だけを示し、`upgrade_verified=false` です。通信断などで `device_action_uncertain` になっても再送や追加の再起動をせず、現地で状態を確認してください。サーバーからの更新開始は未対応です。

## 疎通診断（実験機能・実機未検証）

`screen DIAGNOSTICS` とMCPの `read_router_screen` の `DIAGNOSTICS` は、LAN側のIPv6アドレスの有無、WAN 0のIP設定と、照会用POSTによる経路診断の共有結果を確認します。新たな診断通信や停止要求は送りません。共有結果には宛先との対応を確認できるIDがなく、他の利用者の診断結果の可能性があります。

2.1.5では、同じ応答から管理画面のIP方式の候補を `wan_get_one.protocol_options` に表示します。IPv6は有効時とパススルー時に候補に含みます。候補を確定できない場合は `null` です。IPv6送信元の参照欄は、LANの `global_source_state`・`linklocal_source_state` とWANの `commufa_source_state` に分類だけを表示します。項目なしは `null`、空欄は `empty`、形式不正は `invalid` です。画面の読み取りだけでは送信元を選択せず、到達性も確認しません。

経路結果の照会は既定で1回です。CLIの `screen DIAGNOSTICS --route-checks 5` またはMCPの `read_router_screen` に `{"screen":"DIAGNOSTICS","route_checks":5}` を指定すると、`Requested` の間だけ1秒間隔で最大5回照会します。1〜5の整数を指定できます。完了・エラー時は打ち切ります。Pingや経路診断の開始要求は再送しません。

Pingの停止は独立した操作です。`python3 jcom_router.py preview-setting diagnostics_stop_ping --router 192.168.1.1` またはMCPの `preview_router_setting` に `{"kind":"diagnostics_stop_ping"}` を指定します。宛先は指定できず、他の利用者のPingも停止する可能性があります。承認期限は30秒です。明示承認後に本文なしの停止要求を1回だけ送信します。`ping_stop_response_received` は応答受信を示します。停止の成否や実行中の宛先は確認できません。実機未検証です。

通常の診断では、所有者が通信を許可した単一のグローバルIPをCLIまたはMCP起動時の `--diagnostic-target` に指定します。ホスト名、範囲、LAN内のプライベートアドレスは受け付けません。実際の宛先は出力しないため、承認前に起動引数を確認してください。

IPv6 Pingの送信元はCLIまたはMCP起動時の `--ping-ipv6-source` で選びます。既定の `global` はグローバル宛てです。`linklocal` はLANの `linkLocalAddress`、`commufa` はWAN 0のIPv6 `address` を照合します。後者2つは管理画面の宛先初期値に合わせ、送信元と宛先が異なる `fe80::/64` 内の単一アドレスの場合に限ります。ゾーンID、経路診断、`--max-ttl` との併用はできません。送信元が不明または承認前に変化した場合は中止します。機器が実際に使用する送信元と疎通は未検証です。

LAN側の比較例は `python3 jcom_router.py preview-setting diagnostics_ping --router 192.168.1.1 --diagnostic-target "$APPROVED_LINK_LOCAL_IP" --ping-ipv6-source linklocal` です。MCPでは起動時に同じ宛先と送信元を指定し、`preview_router_setting` に `{"kind":"diagnostics_ping"}` だけを渡します。

```sh
python3 jcom_router.py screen DIAGNOSTICS --router 192.168.1.1
python3 jcom_router.py preview-setting diagnostics_ping --router 192.168.1.1 --diagnostic-target "$APPROVED_IP"
```

診断条件は所有者がCLIまたはMCPの起動時に指定します。管理画面コードの入力範囲を使い、範囲外の値や対象の診断に使えない引数はログイン前に拒否します。実機での受理は未確認です。

| 操作 | 起動引数 | 範囲 | 既定値 |
|---|---|---|---|
| `diagnostics_ping` | `--ping-count` | 1〜256回 | 4回 |
| `diagnostics_ping` | `--ping-size` | 64〜1518バイト | 64バイト |
| `diagnostics_ping` | `--ping-interval-ms` | 100〜3600000ミリ秒 | 1000ミリ秒 |
| `diagnostics_traceroute` | `--max-ttl` | 1〜30ホップ | 20ホップ |

例として上のPing比較コマンドに `--ping-count 2 --ping-size 96 --ping-interval-ms 2000` を加えると、2回、96バイト、2秒間隔の案を表示します。MCP起動時は両方の診断条件を指定できます。承認前に `after_proposed` の `count`、`size`、`interval` または `maxTTL` を確認してください。回数と間隔によっては長時間の通信が続く可能性があります。

- MCPの `preview_router_setting` には `kind` のみを渡します。ツール引数で宛先や回数を変更できません。実行には `--enable-experimental-changes` と、通常の明示承認手順が必要です。CLIは `apply-setting` に `--confirm` も付けて端末で再確認します。
- 開始要求は1回だけです。既存のPingを停止せず、結果待ちの再送もしません。`diagnostic_response_received` は応答の受信を示します。`Requested` は処理中の可能性があり、`Complete` でも疎通成功とは限りません。結果本文と経路上のIPは非表示です。`diagnostic_outcome_uncertain` の場合は再送せず管理画面で確認してください。

## 保護者向けレポート・画像認証・管理者の状態

次の照会は2.1.5の管理画面コードで形式を確認し、モックで検証しました。実機での応答は未確認です。設定は変更しません。

```sh
python3 jcom_router.py screen REPORTS --router 192.168.1.1 --report-type services --period last_week
python3 jcom_router.py screen CAPTCHA --router 192.168.1.1
python3 jcom_router.py screen CHANGE_PASSWORD --router 192.168.1.1
```

MCPの `read_router_screen` では `{"screen":"REPORTS","report_type":"services","period":"last_week"}` のように指定します。画面照会では次の引数はREPORTS専用です。

- `report_type` は all（既定）、sites、services、devices から選びます。
- `period` は today（既定）、yesterday、last_week、last_month、last_90_days から選びます。

REPORTSは管理画面と同じPOSTで集計対象を生成し、サイト・サービス・端末の遮断件数と分類不明の件数を返します。`outside_requested_type` は指定と異なる既知の分類の件数です。例えばサービスを指定したときにサイトの行が1件あれば1を返します。分類不明の行は別に `blocked.unknown` に数えます。期間は要求値で、応答からは検証できません（`period_verified: false`）。本文や閲覧先、端末名を表示せず、ファイル保存も行いません。取得失敗は `unavailable` に示し、0件と区別します。

CAPTCHAは照会用POSTで画像認証の有効状態だけを取得し、画像やトークンは返しません。CHANGE_PASSWORDはCHECKと同じ方法でログイン中の管理者の初期パスワード使用有無と強度区分を確認します。パスワード変更は未対応です。

**管理パスワード候補の強度表示（オフライン）** は、HGJ310V4 2.1.5 の管理画面にある候補入力時の判定を再現します。実際のパスワードや候補をチャット、コマンド引数、MCPの引数に書かないでください。

- CLIは端末で `python3 jcom_router.py check-admin-candidate` を実行し、候補を非表示で入力します。標準入力のパイプは使えません。
- macOSのMCPでは、本人がキーチェーンにサービス名 `jcom-router-admin-candidate`、アカウント名 `candidate` の専用項目を用意した場合だけ、`python3 jcom_router.py mcp --check-admin-candidate` で起動します。`check_admin_password_candidate` を引数なしで呼び出します。起動時に1回判定し、その結果を返します。候補を変えたらMCPを起動し直してください。実機接続モードとは併用できません。キーチェーン項目は自動削除されません。

再入力との一致も確認する場合だけ、次の方法で `--compare-entry` を付けます。

- CLIでは `python3 jcom_router.py check-admin-candidate --compare-entry` を実行し、候補を2回、非表示で入力します。候補を保存せずに確認できます。
- オフラインMCPでは、上記と同じ専用サービスに本人がアカウント名 `confirmation` で再入力用の項目も用意し、`python3 jcom_router.py mcp --check-admin-candidate --compare-entry` で起動します。引数なしの `check_admin_password_candidate` は起動時の判定結果を返します。不要になった専用項目は本人が削除してください。

`confirmation_matches` が `true` なら大文字・小文字と前後の空白を含めて一致、`false` なら不一致です。照合を指定しないとこの項目は返りません。現在の管理パスワードは入力しないでください。

対象は空白を含む印字可能なASCII文字で1〜32文字です。`ui_level` は4文字以下で `weak`、5〜7文字で `medium`、8文字以上でも同じ文字の繰り返し・英字のみ・数字のみなら `medium`、それ以外は `strong` です。**画面上の区分だけでは安全性を判断できません。** 現在値との一致や機器での受理は判定しません。ログイン、本人確認、変更要求は行いません。

画像認証の切替は実験的機能で、実機書込未検証です。CLIの `python3 jcom_router.py preview-setting set_login_captcha --active on --router 192.168.1.1` は有効化の差分だけを確認します。無効化の確認には `off` を使います。MCPでは `preview_router_setting` に `{"kind":"set_login_captcha","active":true}` を渡します。有効化するとCLI・MCPで再ログインできなくなる可能性があり、無効化するとログイン保護が弱まります。管理画面からログインできることを確認してください。明示承認後のapplyでは状態を再照合し、変更用PUTを1回だけ送って有効状態を読み戻します。再ログインの成否は検証しません。

## セキュリティチェック

`review_screens` は、初期パスワード使用中または強度が弱い場合の `CHANGE_PASSWORD`、メインWi-Fiの認証なしの場合の `PRIMARYWIRELESS`、有効なリモート管理・UPnP・DMZ、有効な行があるポートトリガー・常設転送の確認先を返します。画面への移動や設定変更は行いません。空でも未取得の項目は `unavailable` で確認してください。

`panels.ssid_get` の `ui_security_status` は管理画面の認証方式別の表示です。認証なしは `weak`、画面が対応するWPA2・WPA3系の方式は `good`、不明な方式は `null` です。鍵の強度やネットワーク全体の安全性を評価するものではありません。

CLIの `python3 jcom_router.py screen CHECK --router 192.168.1.1` またはMCPの `read_router_screen` に `{"screen":"CHECK"}` を指定します。UPnP、DMZ、リモート管理、WAN側のPing遮断、常設転送とトリガーの有効行数を確認します。ルール件数から外部公開の有無は判定できません。

2.1.5では管理画面に合わせ、先頭2インターフェースのメインWi-Fi認証方式とログイン中の管理アカウントの状態も照会します。初期パスワードの使用有無は照会用POST、強度の区分はユーザー名をクエリに含むGETです。設定変更やパスワードの試行は行いません。アカウント照会はモック検証のみで、アカウント名や認証情報は結果に表示しません。取得失敗や不明な値を無効と扱わず、`unavailable` と各項目を確認してください。

## 回線の信号値と電話回線の状態を調べる

CLI の `screen` と MCP の `read_router_screen` では次の画面を指定できます。各項目を単独で読むには `get` または `read_router_configuration` にパネル名を指定します。

| 画面 | パネルと表示内容 |
|---|---|
| `CABLEMODEM` | `docsis_get` に接続段階、BPI状態、証明書のインストール表示、DOCSIS版。 `docsis_channel_get` に上下りの信号値、`docsis_initial_procedure_get` に接続手順 |
| `MTA` | `network_docsis_mta_line_get` に回線ごとの受話器状態、`network_docsis_mta_proceduce_get` に起動手順 |
| `INITIAL_SCAN` | `frequency_get.initial_frequency_mhz` に初期周波数（MHz） |

`connection_state` の `operational` は機器側の運用状態、`access_denied` はアクセス拒否です。インターネットへの疎通や証明書の有効性は確認しません。チャネルのエラー件数は、下り行数、エラー行数、機器が明示した下り件数が一致した場合だけ対応付けます。

```sh
python3 jcom_router.py docsis --router 192.168.1.1
python3 jcom_router.py mta --router 192.168.1.1
```

MCPの `read_docsis_signal` と `read_mta_status` は引数なしで使えます。確認済みの読み取り先を使い、画面コードで確認した項目に絞って表示します。新しい表示処理はモックで検証済みで、実機画面との数値照合は未実施です。

- `docsis` は上下りの電力レベル（dBmV）、下りのSNR（dB）、訂正可能・訂正不能なエラー件数を返します。エラーの配列と下りチャネルの件数が一致しない場合は対応付けを行いません。周波数・帯域幅に単位の記載がない場合は単位を推測しません。エラー件数だけでは発生率や障害原因を判断できません。
- `mta` の `on_hook` は受話器を置いた状態、`off_hook` は受話器を上げた状態です。通話成立は判別できません。電話番号や接続先は表示しません。
- `null` は取得できなかった値や未対応の形式です。`unavailable` には取得できなかった操作や項目を記載します。

## 再起動予定の照会と部分変更

CLI の `get reboot_schedule_get` または MCP の `read_router_screen`（`screen=FACTORY_RESET`）で、保存済みの有効状態・曜日・時刻を確認できます。画面照会で再起動や初期化は行いません。

曜日と時刻を保ったまま予定を無効にするプレビューは、CLI では `python3 jcom_router.py preview-setting reboot_schedule --router 192.168.1.1 --active off`、MCP では `preview_router_setting` に `{"kind":"reboot_schedule","active":false}` を渡します。有効化は `on` または `true` です。保存済みの予定が無効でも、再度有効にするとその曜日・時刻に通信が切れる可能性があります。

曜日だけを金曜日に変える例は CLI の `python3 jcom_router.py preview-setting reboot_schedule --router 192.168.1.1 --day fri`、MCP の `preview_router_setting` では `{"kind":"reboot_schedule","day":"fri"}` です。時刻だけを変える場合は `--start-time 04:00` または `{"kind":"reboot_schedule","start_time":"04:00"}` を使います。省略した項目は保存済みの値を保ち、無効な予定も無効のままです。

`changed_fields` で変更箇所を確認し、`before` と `after_proposed` で有効状態・曜日・時刻を照合してください。保存済みの予定が不明な場合や承認後の再照合で差がある場合は送信しません。既定は比較のみです。明示承認後は3項目をまとめて1回だけPUTし、設定を読み戻します。即時再起動は要求しません。実機書き込みは未検証です。

## 既存設定の変更を事前に確認する

この節で説明する変更と操作のプレビューは2.1.5向けです。プレビュー自体では設定を送信しません。アドレス、ポート、曜日、時刻は例です。

| MCPツール | kind | kind以外の必須引数 |
|---|---|---|
| `preview_existing_rule` | `preset_forward` | lan_ipv4, external_port, protocol, service_preset（現在のルールが範囲なら external_port_end も必須） |
| `preview_existing_rule` | `change_external_forward` | lan_ipv4, external_port, protocol, new_external_port |
| `preview_existing_rule` | `change_protocol_forward` | lan_ipv4, external_port, protocol, new_protocol（範囲の場合は external_port_end も必須） |
| `preview_existing_rule` | `rename_forward` | lan_ipv4, external_port, protocol, new_rule_label（範囲の場合は external_port_end も必須） |
| `preview_existing_rule` | `edit_forward` | lan_ipv4, external_port, protocol, new_internal_port |
| `preview_existing_rule` | `retarget_forward` | lan_ipv4, external_port, protocol, new_lan_ipv4（範囲の場合は external_port_end も必須） |
| `preview_existing_rule` | `resize_forward` | lan_ipv4, external_port, external_port_end, protocol, new_range_start, new_range_end |
| `preview_existing_rule` | `enable_forward` / `disable_forward` | lan_ipv4, external_port, protocol（範囲指定は external_port_end も必須） |
| `preview_existing_rule` | `delete_forward` | lan_ipv4, external_port, protocol（範囲削除時は external_port_end も必須） |
| `preview_existing_rule` | `edit_reservation` | lan_ipv4（現在使用中の予約IP）, new_lan_ipv4（未使用の変更先） |
| `preview_existing_rule` | `align_reservation_to_current_ip` | lan_ipv4（旧予約IP）, new_lan_ipv4（同じ端末が現在使用中のIP） |
| `preview_existing_rule` | `delete_reservation` | lan_ipv4 |
| `preview_router_setting` | `reboot_schedule` | active（真偽値）、day（mon〜sun）、start_time（00:00〜23:00の毎正時）のうち1項目以上を指定 |
| `preview_router_setting` | `initial_frequency` | frequency_mhz（85〜1002の整数） |
| `preview_router_setting` | `upnp` | active（真偽値） |
| `preview_router_setting` | `set_dmz` | active（真偽値）、有効化時のみ lan_ipv4 |
| `preview_router_setting` | `set_wan_ping_blocking`、`set_icmpv6_blocking`、`set_multicast` | active（真偽値） |
| `preview_router_setting` | `set_vpn_passthrough` | vpn（ipsec、pptp、l2tp）, active（真偽値） |
| `preview_router_setting` | `set_alg` | service（ftp、tftp、sip、ipsec）, active（真偽値） |

```sh
python3 jcom_router.py preview-rule preset_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --service-preset HTTPS
python3 jcom_router.py preview-rule change_external_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --new-external-port 55002
python3 jcom_router.py preview-rule change_protocol_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --new-protocol TCP
python3 jcom_router.py preview-rule rename_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --new-rule-label example
python3 jcom_router.py preview-rule edit_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --new-internal-port 55001
python3 jcom_router.py preview-rule retarget_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP --new-lan-ipv4 192.168.1.21
python3 jcom_router.py preview-rule resize_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --external-port-end 55010 --protocol UDP --new-range-start 55000 --new-range-end 55005
python3 jcom_router.py preview-rule disable_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --protocol UDP
python3 jcom_router.py preview-rule delete_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --external-port-end 55010 --protocol UDP
python3 jcom_router.py preview-rule align_reservation_to_current_ip --router 192.168.1.1 --target 192.168.1.20 --new-lan-ipv4 192.168.1.21
python3 jcom_router.py preview-rule delete_reservation --router 192.168.1.1 --target 192.168.1.20
python3 jcom_router.py preview-setting reboot_schedule --router 192.168.1.1 --active on --day mon --start-time 04:00
python3 jcom_router.py preview-setting upnp --router 192.168.1.1 --active off
python3 jcom_router.py preview-setting set_alg --router 192.168.1.1 --service sip --active off
```

`preview_only` は変更前後の比較、`already_configured` は同じ設定、`review` は対象の重複や依存関係などの確認が必要な状態です。削除案では変更後が `null` になります。予約の移動では現在の接続端末とDHCP配布範囲、移動先の使用状況を照合します。移動元・移動先・削除対象が有効なDMZの転送先の場合や、DMZの状態を確認できない場合は送信しません。承認後にDMZ設定が変われば停止し、送信後は予約一覧とDMZを読み戻します。読み戻しでDMZの変化を検出した場合は結果不明とし、再送しません。一覧にない固定IP端末との競合までは判断できません。

- `change_external_forward` は単一転送の外部ポートのみ、`change_protocol_forward` は単一・範囲転送のプロトコルだけを変更します。選択肢は `TCP`、`UDP`、両方を同時に指定する `TCP/UDP` です。変更後の条件で常設転送、UPnP、ポートトリガーと照合します。元の通信が止まり、別のサービスが公開される場合があります。
- `preset_forward` は既存の転送先と有効状態を維持し、名前・内外ポート・プロトコルを下記のサービス定義で一括変更します。対象の指定には変更前のポートとプロトコルを使います。プレビューで変更後の全項目を確認してください。
- `rename_forward` はカスタム名だけを変更します。新名は英数字・ハイフン・下線の1〜32文字です。大文字小文字を区別せず他のルールと重複する名前を拒否します。定義済みサービスの選択によるポートやプロトコルの自動変更は行いません。新名は引数に含まれるため秘密を使わないでください。応答には新旧の名前を出さず、`label_changed` で差分を示します。
- `retarget_forward` は単一ポートまたは範囲転送の既存ルールの宛先IPだけを変更します。変更先は同じLANで管理画面が指定できる末尾1〜254のアドレスに限定し、上位3オクテットとルーターのサブネットを確認します。接続中の端末とIP予約の一致、常設転送・UPnP・トリガーとの競合を再照合します。有効な転送では外部からの通信が別の端末に届くため、公開先を確認してください。
- `resize_forward` は既存の内外同一ポートの転送を1件だけ変更します。現在の開始・終了を完全一致で指定し、新しい内外共通の範囲を `new_range_start` と `new_range_end` で指定します。単一から範囲への拡張と、範囲から単一への縮小では、単一側の開始と終了を同じ番号にします。端末・プロトコル・有効状態は変わりません。範囲拡大で意図しないサービスが公開されないよう、変更前後のポート数と範囲を確認してください。
- `align_reservation_to_current_ip` は、例えば予約が末尾20で同じ端末が現在21を使用しているとき、予約を21に合わせます。旧予約IPは再割り当てされる場合があります。HTTPSで書き込み可能な管理者を使い、予約と端末のMACアドレス・端末IDが一意に一致し、旧予約IPが空いている場合だけ対応します。送信後は予約一覧とDMZに加え、接続端末も再照合します。別端末への付け替えはできません。実機書き込みは未検証です。
- `disable_forward` は既存の1件を残して停止します。通信が途切れる可能性があります。`enable_forward` は外部からの着信を再び許可する可能性があるため、接続端末、DHCPと予約の有効状態、ほかの常設転送・UPnP・ポートトリガーとの競合を再確認します。両操作ともHTTPSと書き込み可能な管理者が必要です。範囲の一部だけは切り替えられません。全体の切替は未対応です。実機書き込みと外部からの到達性は未検証です。
- `delete_forward` で終了ポートを省略すると単一ポートだけが対象です。範囲削除は内外の開始・終了が同じ既存ルール1件に完全一致する場合に限ります。範囲の中間だけを抜き取る分割削除はできません。実機書き込みは未検証です。

初期周波数の確認には `preview-setting initial_frequency --router 192.168.1.1 --frequency-mhz <事業者指定のMHz値>` を使います。管理画面の入力範囲に合わせ、現在値の単位や応答形式を判別できない場合は停止します。**初期周波数の変更は再起動や回線断につながる可能性があります。** 値を推測して変更しないでください。

### 日時とログの抽出

CLI の `get log_get` と MCP の `read_router_configuration`（`operation=log_get`）では、`settings.entry_count` が取得した行数、`settings.severity_counts` が重要度別の件数です。`LOG_ANALYSIS` 画面でも通常ログと種別指定ログを別々に集計します。追加の通信や抽出条件の変更は不要です。

管理画面の `severity` 列の英字表記を大文字・小文字を区別せずに集計します。例えば `WARN` と `Warning` が各1行、数値が1行なら `{"warning":2,"unknown":1}` です。数値の意味は未確認です。欠損や未知の表記も `unknown` に含め、本文や日時は返しません。取得した配列が空なら `{}`、配列を取得できなければ集計項目を返しません。

種別指定ログと通常ログを比較するには、管理画面で確認したログ名をローカルの `JCOM_UI_LOG_NAME` に設定し、HTTPSでCLIの `screen LOG_ANALYSIS --named-log` に接続先を指定するか、MCPの `read_router_screen` に `{"screen":"LOG_ANALYSIS","named_log":true}` を渡します。指定時だけ追加GETを1回行います。実機未検証です。

`panels.log_get_type.log_count` は指定ログの件数です。`filters_match` は有効状態・分類・期間の一致を示し、比較できない場合は `null` です。ログ本文の一致や機器が指定名を受理したことは判定しません。取得失敗は `unavailable` に記載し、0件とは区別します。ファイル保存・消去は行いません。

`read_router_screen` の `DATE_TIME` と `LOG_ANALYSIS` で現在の設定を確認できます。時刻同期先の名前やアドレス、ログ本文は表示しません。時刻設定の変更はログや時間帯制限、再起動予定に影響する可能性があります。実機書き込みは未検証です。

| `preview_router_setting` の kind | 引数と条件 |
|---|---|
| `set_time_zone` | `zone_index` は[2.1.5の地域番号と代表都市](time_zones.json)から選択。東京は122。夏時間が有効なまま非対応地域に移る操作は拒否 |
| `set_time_zone_and_dst` | `zone_index` と夏時間の `active`（真偽値）を1回のPUTで変更。夏時間非対応の地域では `false` のみ |
| `set_daylight_saving` | `active`（真偽値）。管理画面の夏時間対応地域のみ |
| `add_ntp_server` | `ntp_host` は32文字以内のホスト名かIPv4。最大3件 |
| `edit_ntp_server` | `server_number`（1始まり）と `ntp_host` |
| `delete_ntp_server` | `server_number`。最後の1件は削除不可 |
| `set_log_filter` | `facility`（event、firewall）と `period`（today、yesterday、last_week、last_month、last_90_days）の片方または両方を指定。抽出を有効化 |

```sh
python3 jcom_router.py preview-setting set_time_zone --router 192.168.1.1 --zone-index 122
python3 jcom_router.py preview-setting set_log_filter --router 192.168.1.1 --facility event --period today
```

ログの期間だけを変える場合は CLI の `python3 jcom_router.py preview-setting set_log_filter --router 192.168.1.1 --period yesterday`、MCP の `preview_router_setting` では `{"kind":"set_log_filter","period":"yesterday"}` を使います。種類だけを変える例は `{"kind":"set_log_filter","facility":"firewall"}` です。省略した条件は維持し、保存済みの種類が空の場合だけ管理画面と同じ初期値 `event` を補います。プレビューの `facility_defaulted` と `changed_fields` で補完と変更箇所を確認できます。無効だった抽出も有効になります。ログ本文は表示・保存・消去しません。

`LOG_ANALYSIS` の `log_get` で、保存済みの `facility`、画面の初期値 `initial_facility`、管理者向け候補 `admin_facility_options`、期間候補 `period_options` を確認できます。2.1.5の管理者画面では `system` と `cable_modem` は選択肢から除外されます。この2種類を使う部分変更は拒否します。従来の両項目指定には対応していますが、権限と実機での利用可否は未確認です。

地域番号は CLI の `python3 jcom_router.py time-zones --query Tokyo` または MCP の `list_router_time_zones` に `{"query":"Tokyo"}` を渡して検索できます。数字のみなら地域番号の完全一致、それ以外は代表都市・GMT表記の部分一致です。検索語を省くと全162件を返します。表示は機器の選択肢で、現在の時差や夏時間制度は確認していません。

夏時間が有効な地域から東京へ移す場合は、CLI で `python3 jcom_router.py preview-setting set_time_zone_and_dst --router 192.168.1.1 --zone-index 122 --active off`、MCP で `preview_router_setting` に `{"kind":"set_time_zone_and_dst","zone_index":122,"active":false}` を指定して比較します。NTP設定は維持します。既定はdry-runで、明示承認後に再照合して1回だけ送信し、読み戻しが一致しなければ再送しません。

NTPが有効なときだけ同期先を変更できます。管理画面で番号と同期先を照合してください。独自の夏時間開始・終了日があるときは日時設定を送信しません。時刻の進みとログ本文の増減は設定の照合から除外します。ログの消去は未対応です。

### 設定バックアップ・ログ・保護者向けレポート・OpenVPN設定の保存（実験機能・実機未検証）

**保存ファイルには認証情報や通信履歴が含まれる可能性があります。** ファイルをチャットや公開リポジトリに添付しないでください。実行ユーザーのホームに保存するため、同期やバックアップの対象範囲も確認してください。

| 操作名 | 対象 | ホーム内の保存名 |
|---|---|---|
| `export_router_backup` | ルーターの設定バックアップ。復元は別途承認が必要 | `jcom-backup-<ランダム文字列>.bin` |
| `export_openvpn_profile` | OpenVPNクライアント用ファイルの生成・保存要求。秘密鍵を含む可能性があります | `jcom-openvpn-<ランダム文字列>.bin` |
| `export_router_log` | 現在の抽出条件でルーターが生成するログ。抽出条件は変更しません | `jcom-log-<ランダム文字列>.bin` |
| `export_named_router_log` | 管理画面で確認したログ名を指定して生成を要求。保存内容の範囲は実機未検証 | `jcom-log-<ランダム文字列>.bin` |
| `export_parental_report` | 指定した種類・期間の保護者向けレポート。閲覧履歴や端末情報を含む可能性があります | `jcom-report-<ランダム文字列>.bin` |

ログ名を指定する場合は、起動前に `JCOM_UI_LOG_NAME` を `log_get_type` と同じ条件で設定します。CLIは `preview-setting export_named_router_log`、MCPは `preview_router_setting` に `{"kind":"export_named_router_log"}` を指定します。ログ名は引数で渡せません。指定先のGETでログ配列と抽出設定を確認し、承認時に指定名と抽出設定を再照合します。ログ本文の増減は照合対象外です。指定なしの保存には切り替えません。機器が指定を無視する可能性があるため、保存物は全ログと同様に非公開で扱ってください。ログ消去には対応していません。

既定はdry-runです。CLIの `preview-setting` またはMCPの `preview_router_setting` に操作名を指定します。レポート保存時は種類と期間の両方が必須です。例えばCLIは `preview-setting export_parental_report --report-type services --period last_week` に接続先を指定し、MCPは `{"kind":"export_parental_report","report_type":"services","period":"last_week"}` を指定します。プレビューではレポートを生成しません。

生成・保存にはHTTPS、`--enable-experimental-changes`、起動時に対象を指定する `--enable-device-action` が必要です。CLIでは `apply-setting` で `--confirm` と対話入力 `APPLY`、MCPでは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

保護者向けレポートでは、保存直前の集計に指定外の分類や分類不明の行があれば `report_scope_unconfirmed` を返します。集計要求は送信済みですが、保存要求とファイル取得は行いません（`save_requested: false`）。再送せず、管理画面で種類と期間を確認してください。分類が一致しても、期間や保存ファイルの内容までは保証できません。

承認後に機器と利用者を再照合し、ログの場合は抽出条件も照合します。保存要求はPOST 1回、応答に含まれる同一ルーター上のファイル取得はGET 1回までです。保護者向けレポートは保存直前に照会用POSTで1回集計し、失敗時は保存しません。管理画面と同じくレポートのファイル取得には認証トークンを付けません。保存要求には集計IDがないため、他の管理者による同時集計は避け、保存後に内容を確認してください。外部URL、リダイレクト、APIパス、未対応のファイル名や形式、16 MiBを超えるデータは拒否し、失敗時は再送しません。保存先の指定や既存ファイルの上書きはできません。

OpenVPNは共通コードで生成用POSTと応答をファイルパスとして扱う処理を確認しました。HGJ310V4での対応、実際の応答形式と取得条件は未確認です。プレビュー時と承認後にVPNサーバーの設定を照合し、変化があれば送信しません。生成応答の `path` に同一機器のルートから始まる `.ovpn`、`.conf`、`.zip` のパスがある場合だけ、認証付きで取得を試みます。テキストはクライアント指定と接続先の行、ZIPは形式だけを確認します。保存後に展開、インポート、VPN接続は行いません。ルーター設定の復元用ファイルには使えません。

`private_file_saved` はローカルに新規ファイルを作成したことを示します。権限は所有者のみ読み書き可能な0600です。応答には保存名とバイト数を含み、本文やルーターが返したパスは表示しません。内容の正しさや復元可能性は未確認です。

### 設定バックアップからの復元（実験機能・実機書込未検証）

**設定や管理パスワード、接続先IPが変わり、再起動や通信断が起こる可能性があります。** 所有者が同じ機器から保存した信頼できるファイルを選び、有線での復旧方法を確認してください。内容や機種との互換性は判定できません。

- CLIの `preview-setting restore_router_backup` またはMCPサーバーの起動時に、所有者が `--restore-file` でファイルを指定します。HTTPS専用です。MCPではプレビューだけでも起動時に `--enable-device-action restore_router_backup` を指定します。MCPのツール引数ではパスやファイル内容を指定できません。
- 対象は実行ユーザー所有の空でない通常ファイル（.bin または .conf、最大16 MiB）です。シンボリックリンク、グループや他人が書き込めるファイル、ログ・レポート用の保存名は拒否します。起動時とプレビュー時、送信直前に内容を照合します。
- 既定はプレビューのみです。適用には `--enable-experimental-changes` と `--enable-device-action restore_router_backup` が必要です。MCPでは `preview_router_setting` に `kind=restore_router_backup` を指定し、所有者の承認後、30秒以内に `apply_existing_change` に使い切りの `preview_id` と `confirm=true` を渡します。CLIでは `apply-setting` の起動時にもファイルを指定し、`--confirm` と端末での `APPLY` 入力が必要です。
- ファイルを1回だけ送信し、同じ機器の情報を再取得します。`restore_response_received` は応答と同一機器への到達を示すだけです。復元結果は `restore_verified=false`、`changes_applied=null` です。通信断などで `device_action_uncertain` になっても再送・追加再起動をせず、現地で状態を確認してください。

### Wi-Fiの状態とゲスト接続

CLIの `screen` とMCPの `read_router_screen` で確認できます。下記の追加照会は2.1.5の画面コードで呼び出しを確認し、モックで検証しました。実機での応答は未確認のため `experimental_read` として集計します。帯域構成が不明な場合や取得できない項目は `unavailable` を確認してください。

| 画面 | 追加照会 | 表示対象 |
|---|---|---|
| PRIMARYWIRELESS | ssid_bandsteering_get、ssid_get、ssid_accesscontrol_get | 共通設定と各帯域のSSID名・認証方式の一致、有効状態、認証方式、非公開・端末分離設定、指定時のみアクセス制御 |
| GUESTWIRELESS | ssid_list_all、ssid_get、ssid_accesscontrol_get、radio_get | 先頭2インターフェースの無線状態・帯域制限とゲスト番号、有効状態、認証方式。指定時のみ非公開・端末分離・インターネット限定設定とアクセス制御 |
| ADVANCED_SETTING | radio_get | 無線の有効状態、設定チャネル・候補一覧・帯域幅・出力・無線規格・拡張方向・802.11n保護、ビームフォーミング、MU-MIMO、WMM、ビーコン・DTIM間隔 |

メインは各帯域、ゲストは番号を指定したSSIDの `ssid_get` で、認証方式（`security`）と暗号方式（`encryption`）を確認できます。個人用は `personal`、企業用は `enterprise` の設定から、画面定義にある `AES`、`AES/TKIP`、`TKIP` だけを返します。共通設定と帯域の両方で判別できた場合は `steering_match.encryption` に一致・不一致を表示します。項目の省略から暗号なしとは判断できません。端末が実際に使った暗号方式は分かりません。パスワード、RADIUSの共有鍵、サーバーの実アドレスと設定ポート番号は表示しません。

企業向け認証で `security.enterprise.radius` を取得できた場合、メイン・共通設定と番号指定したゲストの `radius` に次の照合結果を表示します。追加通信は行いません。実機照合は未検証です。

- `server_format_ok` はIPv4表記で末尾が1〜254、`port_format_ok` はポート番号が1〜65535の整数または1〜5桁の半角数字なら true です。欄が欠けている場合も false になります。
- `uses_default_port` は画面の既定値1812と一致するかを示します。ポートを判定できなければ null です。
- メインの共通設定と帯域の両方で取得できた場合、`steering_match.radius_server` と `steering_match.radius_port` にそれぞれの一致を表示します。形式を確認できない項目は null です。共有鍵の一致、サーバーへの到達性、認証の成否は判定しません。

```sh
python3 jcom_router.py screen GUESTWIRELESS --router 192.168.1.1
python3 jcom_router.py screen GUESTWIRELESS --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py screen PRIMARYWIRELESS --router 192.168.1.1 --interface-id 0 --ssid-index 0
python3 jcom_router.py preview-setting set_guest_wifi --router 192.168.1.1 --interface-id 0 --ssid-index 1 --active off
```

MCPの `read_router_screen` では、例えば `{"screen":"GUESTWIRELESS","interface_id":0,"ssid_index":1}` で対象を指定します。メインは番号0、ゲストはそのインターフェースの一覧にある正の番号を使います。番号を両方省略するとアクセス制御は照会しません。

`ssid_accesscontrol_get` は有効状態（`active`）、許可リスト方式かどうか（`allow`）、登録件数（`rule_count`）と上限（`max_rules`）を対象番号・帯域とともに返します。残り登録枠は `remaining_rules` です。全ルールの番号が一意に確認できた場合は `rule_ids`、有効な許可リストの最後の1件を保護するかを示す `last_allow_rule_protected`、全削除の件数確認に使える `clear_count` を返します。リストが有効または空の場合、`clear_count` は `null` です。これらの表示は削除の承認を兼ねません。メインSSIDの削除対象ルールは種類が `primary`、番号が0と明示されたSSIDに限定します。端末名やMACアドレスは表示しません。ゲスト詳細では取得できた場合に限り `hiddenSSID`、`APIsolate`、`internetOnly` を返します。項目の欠落や `unavailable` は無効や0件を意味しません。アクセス制御の追加・編集・有効切替は未対応です。

MCPの `preview_router_setting` では `kind=set_guest_wifi` と `interface_id`、`ssid_index`、`active`（真偽値）を指定します。番号は例です。SSID名やパスワードは表示しません。管理画面で対象を照合し、有効化によるゲスト接続の許可や無効化による切断を確認してください。メインの番号0は指定できません。有効化は WPA2-PSK、WPA3-SAE、WPA3-SAE/WPA2-PSK に限定します。有効化には対象の無線が有効で、帯域制限がないことが必要です。承認後に有効状態だけを1回送信し、同じインターフェースの一覧全体を照合します。有効化時は帯域構成と対象の無線設定も承認前後と送信後に照合します。制限中もゲストの無効化は可能です。実機書き込みは未検証です。

### ゲストWi-Fiの名前変更・SSID非表示・端末間分離・インターネット専用設定（実験機能・実機書込未検証）

Enterprise認証のゲスト・メイン・共通設定を比較するには、詳細のRADIUSサーバーのIPv4形式とポート番号を確認できる必要があります。一覧にも詳細がある場合は両者を照合し、共通設定では2.4GHzと5GHzの両方とも照合します。サーバーのアドレスとポート番号は表示しません。共有鍵は比較せず、認証の成否は判定しません。認証方式の変更や自動的な有効化は行いません。

**認証付きゲストは比較のみです。** 停止中・有効中ともにWPA2-PSK、WPA2/WPA-PSK、WPA3-SAE、WPA3-SAE/WPA2-PSK、WPA2-Enterprise、WPA2/WPA-Enterpriseの変更案を確認できます。例えば停止中のゲストを非表示にする案は `preview_router_setting` に `{"kind":"set_guest_hidden","interface_id":0,"ssid_index":1,"active":true}` を渡します。認証方式を一覧と詳細で照合し、パスワードは比較も表示もしません。`status: review` では承認IDを発行せず、明示承認があっても送信しません。以下の適用条件を満たすために認証を解除しないでください。

`rename_guest_wifi` は停止中のゲストの名前だけを変更します。起動前にローカル環境変数 `JCOM_GUEST_SSID` に新しい名前を設定してください。英数字・ハイフン・下線の1〜32文字に限定し、第3帯域がある場合も含め全帯域の既存SSIDと大文字小文字を区別せず照合します。名前をチャットや引数に入力する必要はありません。プレビューには新旧の名前を表示しないため、対象と新しい名前は手元で確認してください。MCPの `preview_router_setting` には `kind=rename_guest_wifi`、`interface_id`、`ssid_index` だけを指定します。承認時に名前が変わっていれば送信しません。

`set_guest_hidden` はSSID非表示、`set_guest_isolation` は端末間通信の分離を切り替えます。MCPの `preview_router_setting` には `kind`、`interface_id`（0か1）、`ssid_index`（正の番号）、`active`（選んだ機能の真偽値）を指定します。ゲスト自体は無効のままです。SSID非表示だけでは接続を制限できません。

`set_guest_internet_only` は同じ引数でインターネット専用設定を切り替えます。管理画面の共通処理に合わせて、オンにすると端末間分離（`APIsolate`）もオンになり、オフに戻しても分離は維持します。プレビューで両項目を確認してください。解除すると次回ゲストを有効にしたときにLANへ接続できる可能性があります。ゲスト編集の送信形式と共通処理はコードで確認しましたが、この機種のゲスト画面での表示と実機での効果は未確認です。

```bash
python3 jcom_router.py preview-setting rename_guest_wifi --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py preview-setting set_guest_hidden --router 192.168.1.1 --interface-id 0 --ssid-index 1 --active on
python3 jcom_router.py preview-setting set_guest_isolation --router 192.168.1.1 --interface-id 0 --ssid-index 1 --active on
python3 jcom_router.py preview-setting set_guest_internet_only --router 192.168.1.1 --interface-id 0 --ssid-index 1 --active on
```

上記の操作は停止中のゲスト専用です。一覧と詳細の共通項目が一致し、認証方式が `NONE` で認証情報がなく、アクセス制御が無効でルールもないことが条件です。認証付きSSIDの資格情報の保持方法は未確認です。インターネット専用時の分離解除も拒否します。認証方式、パスワードの変更や再起動は行いません。

ゲスト一覧の各帯域にある `radio.active` は無線自体の有効状態です。`olsWifi` がある場合は `radio.wlan_restricted` が制限あり（true）、制限なし（false）、判定不能（null）を表します。無線を取得できない場合はゲスト一覧を残し、`unavailable` に `radio_get[番号]` を記載します。

**有効なゲストの編集**には次の専用操作を使います。有効化と同じく、対象の無線が無効、制限中、判定不能の場合は送信しません。送信後に無線設定が変化した場合は結果不明として再送しません。認証情報とアクセス制御については停止中と同じ条件です。認証を解除して使わないでください。ゲスト自体は有効なままで、接続中の端末から管理画面やLANに届かなくなる可能性があります。別の管理経路を確保してください。

| 操作名 | 変更内容 |
|---|---|
| `rename_active_guest_wifi` | 名前だけを変更する。新しい名前は停止中と同じく起動環境の `JCOM_GUEST_SSID` から取得。端末の再接続が必要になる場合があります |
| `set_active_guest_hidden` | `active=true` で非表示、`false` で周囲の端末に名前を表示する。認証なしのままで、非表示でも接続を防げません |
| `isolate_active_guest` | 端末間分離だけをオンにする |
| `disable_active_guest_isolation` | 端末間分離だけを解除する。インターネット専用設定と管理画面へのアクセス（`webUIAccess`）が両方とも無効と確認できる場合に限ります。認証なしのゲストに接続した第三者が他の端末と通信できる可能性があります |
| `restrict_active_guest_to_internet` | インターネット専用と端末間分離を両方オンにする |
| `disable_active_guest_internet_only` | インターネット専用設定だけを解除する。端末間分離が有効で管理画面へのアクセスが無効の場合に限ります。分離は維持しますが、第三者がLAN内の機器にアクセスできる可能性があります |

MCPの `preview_router_setting` には `kind`、`interface_id`（0か1）、`ssid_index`（正の番号）を渡します。`set_active_guest_hidden` のみ `active` も必要です。名前変更、有効なゲストの表示切替、端末間分離またはインターネット専用設定の解除は全帯域の一覧を照合します。ゲストのSSID更新形式と共通の設定項目はコードで確認しました。ゲスト画面でのインターネット専用スイッチの表示と実際の通信への影響は未確認です。CLIでの確認例は次のとおりです。

```sh
python3 jcom_router.py preview-setting rename_active_guest_wifi --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py preview-setting set_active_guest_hidden --router 192.168.1.1 --interface-id 0 --ssid-index 1 --active on
python3 jcom_router.py preview-setting isolate_active_guest --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py preview-setting disable_active_guest_isolation --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py preview-setting restrict_active_guest_to_internet --router 192.168.1.1 --interface-id 0 --ssid-index 1
python3 jcom_router.py preview-setting disable_active_guest_internet_only --router 192.168.1.1 --interface-id 0 --ssid-index 1
```

既定はdry-runです。HTTPSで `--enable-experimental-changes` と `--enable-device-action` に対象の操作名を指定し、CLIは `apply-setting` と `--confirm`、対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。再照合後に設定全体をPUTで1回送信し、ゲスト画面の各帯域の一覧・対象の詳細・アクセス制御を読み戻します。通信失敗や想定外の差分があれば再送せず管理画面で確認してください。

### ゲストWi-Fiの個別削除（実験機能・実機書込未検証）

`delete_guest_wifi` はゲストSSIDとその認証設定を削除します。接続を一時停止する場合は `set_guest_wifi` で無効化します。管理画面と `GUESTWIRELESS` で帯域と番号を照合してください。以下は送信しない例です。

```sh
python3 jcom_router.py preview-setting delete_guest_wifi --router 192.168.1.1 --interface-id 0 --ssid-index 1
```

MCPは `preview_router_setting` に `kind=delete_guest_wifi`、`interface_id`（0か1）、`ssid_index`（正の番号）を指定します。無効化済みで、アクセス制御が無効かつルールが0件のゲストに限定しています。無効化やルール削除は自動実行しません。

HTTPSと `--enable-experimental-changes` に加え、起動時に `--enable-device-action delete_guest_wifi` が必要です。CLIは `apply-setting` で `--confirm` と対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` を指定します。機器、利用者、帯域構成、ゲスト画面のSSID一覧、対象の詳細とアクセス制御を再照合します。DELETEは1回です。読み戻しで対象だけが一覧から消えたことを確認します。応答不明や他の差分があれば再送せず管理画面で確認してください。

### SSID別アクセス制御ルールの削除（実験機能・実機書込未検証）

管理画面で対象のSSIDとルール番号を照合してください。許可リストから削除すると端末が接続できなくなる場合があります。拒否リストから削除すると接続できる端末が増える場合があります。以下は差分確認だけを行う例です。

```sh
python3 jcom_router.py preview-setting delete_ssid_access_rule --router 192.168.1.1 --interface-id 0 --ssid-index 1 --rule-id 4
python3 jcom_router.py preview-setting clear_ssid_access_rules --router 192.168.1.1 --interface-id 0 --ssid-index 0 --clear-rule-count 2
```

MCPでは `preview_router_setting` に `kind`、`interface_id`、`ssid_index` と次の引数を渡します。

- `delete_ssid_access_rule` は `rule_id` で1件を指定します。有効な許可リストの最後の1件は削除できません。
- `clear_ssid_access_rules` は `clear_rule_count` に現在の登録件数を指定します。対象SSIDのアクセス制御が無効で、件数が1件以上かつ一致する場合に限ります。有効なリストの全削除を目的に自動で無効化することはありません。

どちらも既定はdry-runです。プレビューの `ssid_active` は対象SSIDの有効状態、`before.active` はアクセス制御の有効状態です。ゲストは一覧と詳細で番号、種類、名前、有効状態を照合し、一覧に認証方式がある場合は詳細との一致も確認します。名前やパスワードは表示しません。明示承認後にSSIDとルール一覧を再照合します。件数が同じでも内容が変われば中止します。削除要求は1回だけ送信し、対象SSIDと残ったルールを読み戻します。結果が不明な場合は再送せず管理画面で確認してください。

### 停止中のメインWi-Fi編集（実験機能・実機書き込み未検証）

ルーターモードでバンドステアリングが無効、WPS受付中でないときに限ります。選択した帯域のSSID番号0が停止中で、認証方式が `NONE`、認証情報・アクセス制御・登録ルールがない場合だけ適用できます。操作のために既存の認証を解除しないでください。

| MCPの `preview_router_setting` の kind | 引数と動作 |
|---|---|
| `rename_primary_wifi` | `interface_id` で帯域を指定。新しい名前は起動前にローカル環境変数 `JCOM_PRIMARY_SSID` に設定します。英数字・下線・ハイフンの1〜32文字で、全帯域のSSID一覧と大文字小文字を区別せず重複を確認します |
| `set_primary_hidden` | `interface_id` と `active` を指定。真でSSIDを非表示にします |
| `set_primary_isolation` | `interface_id` と `active` を指定。真で端末間通信を分離します。インターネット専用時は解除できません |
| `set_primary_internet_only` | `interface_id` と `active` を指定。真でインターネット専用と端末間分離を有効にします。偽で専用設定だけを解除し、分離は維持します |

専用設定を解除すると次回SSIDを有効にしたときにLANへ接続できる可能性があります。プレビューの `internetOnly` と `APIsolate` を両方確認してください。`active` は選んだ機能の指定で、SSID自体は停止状態を維持します。

CLIの比較例は `python3 jcom_router.py preview-setting set_primary_hidden --router 192.168.1.1 --interface-id 0 --active on` です。帯域番号は `screen PRIMARYWIRELESS` で確認します。SSID名は表示しません。非表示や分離だけでは無線接続の認証はできません。

既定は比較のみです。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action` に同じ操作名、30秒以内の明示承認が必要です。送信直前に設定と対象を再照合し、SSID設定全体を1回PUTします。全帯域の一覧と対象の詳細・アクセス制御を読み戻します。失敗や不一致時は再送しません。SSIDは停止状態を維持します。管理画面が別途行うWi-Fi再起動は要求しません。再起動なしでの設定受理や運用時の反映は未確認です。

### 認証付きメインWi-Fiの変更案（比較のみ）

バンドステアリングが無効な場合、停止中・有効中の各帯域で `WPA2-PSK`、`WPA2/WPA-PSK`、`WPA3-SAE`、`WPA3-SAE/WPA2-PSK`、`WPA2-Enterprise`、`WPA2/WPA-Enterprise` の名前変更・表示切替・端末間分離・インターネット専用設定を比較できます。各操作の帯域やアクセス制御などの条件は認証なしの場合と共通です。例えば有効な帯域の非表示案はMCPの `preview_router_setting` に `{"kind":"set_active_primary_hidden","interface_id":0,"active":true}` を渡して確認します。

一覧と詳細の認証方式を照合し、`status: review`、`can_apply: false` を返します。パスワードは照合も表示もせず、認証情報を維持できるか未確認のため承認IDを発行しません。明示承認や起動時の許可があっても送信できません。比較のために認証を解除しないでください。

### 有効なメインWi-Fiの帯域別編集（実験機能・実機書き込み未検証）

`screen PRIMARYWIRELESS` で帯域番号を確認します。対象帯域とSSID番号0がともに有効で、認証方式が `NONE`、認証情報・アクセス制御・登録ルールがない場合だけ適用できます。ルーターモード、バンドステアリング無効、WPS受付停止が条件です。利用のために認証を解除しないでください。接続が切れる可能性があるため、有線の管理経路を確保してください。

| MCPの `preview_router_setting` の kind | 引数と動作 |
|---|---|
| `rename_active_primary_wifi` | `interface_id` を指定。新しい名前は起動環境の `JCOM_PRIMARY_SSID` で指定し、停止中と同じ条件で全帯域の重複を確認します。端末の再接続が必要になる場合があります |
| `set_active_primary_hidden` | `interface_id` と `active` を指定。真で非表示、偽で認証なしのSSID名が周囲に表示されます。非表示でも接続は防げません |
| `isolate_active_primary` | `interface_id` を指定。端末間分離を有効にします |
| `restrict_active_primary_to_internet` | `interface_id` を指定。インターネット専用設定と端末間分離を両方有効にします |
| `disable_active_primary_internet_only` | `interface_id` を指定。端末間分離を維持してインターネット専用設定を解除します。第三者がLAN内の機器にアクセスできる可能性があります |
| `disable_active_primary_isolation` | `interface_id` を指定。インターネット専用設定が無効のときだけ端末間分離を解除します。第三者が他の端末と通信できる可能性があります |

CLIの比較例は `python3 jcom_router.py preview-setting isolate_active_primary --router 192.168.1.1 --interface-id 0` です。SSID自体は有効のままです。解除操作は管理画面へのアクセス（`webUIAccess`）が明示的に無効の場合に限ります。有効化の許可は流用できません。

既定はdry-runです。HTTPS、`--enable-experimental-changes`、`--enable-device-action` に対象の操作名、30秒以内の個別承認が必要です。全帯域のSSID一覧、対象の無線設定・SSID詳細・アクセス制御などを再照合し、設定を1回PUTして読み戻します。失敗や不一致時に再送しません。管理画面が別途行うWi-Fi再起動は要求しません。読み戻しが一致しても実際の表示や通信制限は未検証です。

### バンドステアリングの照合と共通設定（実機未検証）

`screen PRIMARYWIRELESS` とMCPの `read_router_screen` では、`panels.ssid_bandsteering_get` にバンドステアリングの有効状態と取得できた共通設定を表示します。`panels.ssid_get` の各帯域の `steering_match` は、保存された共通設定とのSSID名（`ssid_name`）、認証方式（`security_type`）、非表示（`hiddenSSID`）、端末間分離（`APIsolate`）、インターネット専用（`internetOnly`）の一致を示します。片方だけにある表示・分離・インターネット専用設定は `null`、両方にない項目は省略します。共通設定を取得できない場合は比較全体を省略します。無効時の差異は異常を意味しません。SSID名は表示せず、パスワードは比較しません。バンドステアリングの有効化は次の条件に限り実験対応しています。

`ssid_bandsteering_update` は共通設定の一部に限った実験対応です。保存済みの画面コードには4か所の呼び出しがあります。適用できるのは既に有効な2.4GHz・5GHzの2帯域で、共通設定と各メインSSIDが同名かつ認証なし（`NONE`）の場合だけです。**この操作のために認証を解除しないでください。** 認証付きの設定や未知の共通項目がある場合は送信しません。

既にバンドステアリングが有効で、共通設定と両帯域の名前、上記のPersonalまたはEnterpriseの認証方式、暗号化、表示・分離・インターネット専用設定が一致する場合は、次の表の有効化以外の操作を比較できます。例えば `preview-setting hide_shared_wifi` は非表示にする案を返します。パスワードの一致は未確認です。`status: review` となり、承認IDの発行や送信は行いません。

| CLIの `preview-setting` とMCPの `preview_router_setting` の操作名 | 変更内容 |
|---|---|
| `enable_band_steering` | 無効なバンドステアリングの有効化を比較します。送信できるのは両帯域と共通設定で名前・認証なし・表示状態・分離・インターネット専用設定が一致し、両帯域で管理画面アクセスとアクセス制御が無効、アクセス制御ルールが0件の場合に限ります |
| `rename_shared_wifi` | 両帯域の共通SSID名を変更します。端末の再接続が必要になる場合があります |
| `hide_shared_wifi` | 共通SSID名を非表示にします。認証の代わりにはなりません |
| `show_shared_wifi` | 共通SSID名を表示します。周囲の第三者が認証なしで接続する可能性があります |
| `isolate_shared_wifi` | 端末間分離を有効にします |
| `restrict_shared_wifi_to_internet` | インターネット専用と端末間分離を有効にします |
| `disable_shared_wifi_internet_only` | 端末間分離を維持してインターネット専用設定を解除します。第三者がLAN内の機器にアクセスできる可能性があります |
| `disable_shared_wifi_isolation` | インターネット専用設定が無効のときだけ端末間分離を解除します。第三者が他の端末と通信できる可能性があります |

認証付きのPersonal・Enterpriseでも、バンドステアリングが無効なときに `enable_band_steering` で有効化の変更案を確認できます。共通設定と両帯域の名前・認証方式・暗号化・非表示・端末間分離・インターネット専用設定の一致が必要です。EnterpriseではRADIUSサーバーとポートも照合します。両帯域で管理画面アクセスとアクセス制御が無効で、アクセス制御ルールがないことも確認します。パスワードや共有鍵は比較しません。**認証付きの場合は比較専用**で、明示承認を指定しても `status: review` を返し、承認IDの発行や設定送信は行いません。

有効化の比較にはCLIで `preview-setting enable_band_steering`、MCPで `{"kind":"enable_band_steering"}` を使います。送信後は共通設定が有効になり、帯域別設定やアクセス制御が変化していないことを照合します。実際の帯域選択は未検証です。無効化は影響の確認だけに対応しています。

バンドステアリングが有効な場合は、CLIの `screen PRIMARYWIRELESS` またはMCPの `read_router_screen` に `{"screen":"PRIMARYWIRELESS"}` を指定すると、`panels.steering_disable_impact` に無効化の影響を表示します。追加の通信はありません。

- 管理画面コードでは共通設定に加えて各帯域のメインSSIDも更新します。`ui_settings_write_count` は2帯域なら3回、3帯域なら4回です。続くWi-Fi再起動要求（`ui_requests_wifi_restart`）はこの件数に含みません。実機での実行回数は未確認です。
- `primary_ssid_updates` には帯域別に、現在の共通設定と異なる項目（`different_fields`）と照合できない項目（`unknown_fields`）を表示します。詳細取得に失敗した帯域も `detail_available: false` として残します。変更後のSSID名や認証情報は判定しません。
- 複数回の設定送信が必要なため `can_apply: false` です。CLI・MCPから無効化や再起動は行いません。

分離やインターネット専用設定の解除時は両帯域のメインSSIDで管理画面アクセスとアクセス制御が無効で、ルールがなく、分離とインターネット専用設定が共通設定と一致する必要があります。操作ごとに個別の許可が必要です。共通設定以外の帯域別設定やアクセス制御の変化は結果不明として扱います。

名前変更の比較は、起動前にローカル環境変数 `JCOM_SHARED_SSID` に新しい名前を設定し、CLIで `preview-setting rename_shared_wifi` に接続先を指定するか、MCPで `{"kind":"rename_shared_wifi"}` を指定します。英数字・下線・ハイフンの1〜32文字に限り、ゲストを含む両帯域の既存名と大文字小文字を区別せず照合します。名前は引数で渡せません。比較結果にも表示しないため、承認前にローカルで確認してください。

MCPの比較例は `{"kind":"isolate_shared_wifi"}` です。追加引数はありません。管理画面に接続できなくなる可能性があるため有線接続で確認してください。既定はdry-runです。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action` での操作名指定、個別の明示承認が必要です。MCPの承認IDは30秒間、1回だけ有効です。

共通設定と各帯域を再照合し、共通設定だけを1回PUTします。認証なしのメインSSIDと共通設定では画面の送信処理に合わせて `security` 内の `personal` と `enterprise` を省きます。名前変更では共通設定と両帯域のメインSSID一覧・詳細すべてで新しい名前を確認します。読み戻しで予定外の差分や一部だけの反映があれば結果不明とし、再送しません。管理画面が続けて行うWi-Fi再起動は要求しません。実機書き込み、実際の端末間通信の制限、再起動なしで反映されるかは未検証です。

### WPSボタン方式（実験機能・実機未検証）

`read_router_screen` の `PRIMARYWIRELESS` で `panels.wps_get` に受付状態を表示します。受付中は判定できる場合だけ残り秒数も表示します。PINの入力・表示は行いません。

受付を開始せずに条件を調べるには、CLIで `python3 jcom_router.py screen PRIMARYWIRELESS --router 192.168.1.1 --wps-readiness`、MCPでは `read_router_screen` に `{"screen":"PRIMARYWIRELESS","wps_readiness":true}` を指定します。SSID番号指定とは併用できません。帯域ごとに無線状態を1回追加照会します。

`panels.wps_readiness.start_conditions_met` は照会時にこのツールの開始条件を満たすかを示します。受付中や受付状態不明の場合も偽になります。接続成功を保証するものではありません。`bands` の `condition` で各帯域を確認できます。

| condition | 意味 |
|---|---|
| `eligible` | この帯域の開始条件を満たす |
| `radio_off`、`ssid_off` | 無線またはメインSSIDが停止中。判定対象から除外 |
| `hidden`、`unsupported_security` | 非公開またはツールの対応外の認証方式 |
| `wlan_restricted`、`air_mode_unknown` | 有効な帯域の利用制限あり、または無線モードを判定できないためWPS開始不可 |
| `radio_unknown`、`ssid_unknown`、`visibility_unknown`、`security_unknown` | 無線、メインSSID、公開状態、認証方式のいずれかが不明 |

| `preview_router_setting` の kind | 動作 |
|---|---|
| `start_wps_button` | ボタン方式の受付開始。直前の状態が取消・失敗・成功のいずれかで、有効なメインSSIDが1つ以上あり、すべて公開かつWPA2-PSKまたはWPA3-SAE/WPA2-PSKのときに限定 |
| `cancel_wps_button` | 進行中の受付を停止。承認の有効期限は表示された残り時間まで。再照合で残り時間が予測と2秒を超えてずれた場合は中止 |

**受付中は近くの意図しない端末が接続する可能性があります。** 取消は他の利用者にも影響します。受付ごとの識別子は確認できないため、同時操作は避けてください。以下は状態照会と比較のみです。

```sh
python3 jcom_router.py screen PRIMARYWIRELESS --router 192.168.1.1
python3 jcom_router.py preview-setting start_wps_button --router 192.168.1.1
python3 jcom_router.py preview-setting cancel_wps_button --router 192.168.1.1
```

明示承認後は1回だけ要求し、固定の状態照会先を1回読み戻します。応答内のURLには接続しません。`wps_state_observed` は期待した受付状態を確認したことを示します。開始時は帯域一覧、各帯域の無線設定、有効な帯域のメインSSID設定も再照合します。`settings_match` が `true` の場合だけ受付確認とし、差分がある場合（`false`）や照合できない場合（`null`）は `wps_outcome_uncertain` を返します。目的の端末が接続したかは別途確認が必要です。`wps_outcome_uncertain` の場合も再送しません。

### 無線チャネルの測定と共有結果（実験機能・実機未検証）

既存の結果だけを見るには、MCPの `read_router_screen` に `{"screen":"ADVANCED_SETTING","interface_id":0}` を指定します。`panels.scan_result.channel_counts` はチャネル別の検出件数です。番号を省略すると測定結果は取得しません。SSID、MACアドレス、個別の電波強度は表示しません。件数だけでは帯域の使用率や通信品質は判定できません。

新しい測定は `preview_router_setting` に `{"kind":"measure_wifi_channels","interface_id":0}` を指定して対象を確認します。以下の例はどちらも測定を開始しません。

```sh
python3 jcom_router.py screen ADVANCED_SETTING --router 192.168.1.1 --interface-id 0
python3 jcom_router.py preview-setting measure_wifi_channels --router 192.168.1.1 --interface-id 0
```

**測定中は無線通信に影響する可能性があります。** 実験機能の有効化と明示承認後、対象帯域を再照合して測定を1回だけ要求します。指定待ち時間が0〜10秒の整数の場合だけ、その時間を待って結果を1回照会します。拒否時は `measurement_rejected`、待ち時間が範囲外、通信断、結果準備中などの場合は `measurement_uncertain` です。自動再送しません。`shared_result_received` は共有結果の取得を示します。取得時刻と今回の要求との対応は未確認です。

### 無線詳細の変更（実験機能・実機書き込み未検証）

`ADVANCED_SETTING` の `panels.radio_get` で帯域を確認し、`preview_router_setting` に `interface_id` と次の引数を指定します。ルーターモード限定で、対象帯域の全SSIDに影響します。

`olsWifi` がある場合は、`air_mode` とホーム画面の帯域制限の判定 `wlan_restricted` を表示します。モード2は5GHz、モード3は2.4GHzと5GHzの両方で制限あり、モード4は両方で制限なしです。制限なしでも電波の稼働や接続は保証されません。判定できない帯域や値では `null` を返します。制限あり・判定不能のときは対象帯域の無線切替、詳細変更、有効なメインSSIDの編集を中止します。共通SSID編集では両帯域、WPS開始では有効な全帯域を確認します。WPS取消は帯域制限の影響を受けません。詳細変更では確認済みのモード値を保持し、項目がない場合は補いません。

| kind | 指定内容 |
|---|---|
| `set_radio_active` | `active` で無線の有効切替。有効化時はメインと有効な各SSIDのWPA2/WPA3個人認証を確認 |
| `set_radio_wmm` | `active` でWMMの有効切替 |
| `set_radio_beamforming` | `active` でビームフォーミングの有効切替。無効化にはMU-MIMOがオフであることが必要 |
| `set_radio_mumimo` | `active` でMU-MIMOの有効切替。ビームフォーミングがオンのときだけ変更可能 |
| `set_radio_beacon` | `beacon_ms` は40〜1000ミリ秒 |
| `set_radio_dtim` | `dtim_interval` は1〜15 |
| `set_radio_channel` | `channel` は `auto` または `available_channels` にある番号を文字列で指定 |
| `set_radio_bandwidth` | `bandwidth` は2.4GHzで `auto`、`20`、`40`、5GHzで `20`、`40`、`80`、`160` の文字列。固定チャネル時のみ |
| `set_radio_output_power` | `output_power` は high、medium、low |
| `set_radio_wireless_mode` | `wireless_mode` は下記の帯域別の規格 |
| `set_radio_sideband` | `sideband` は upper または lower。2.4GHzの40MHzで拡張方向を選べる場合のみ |
| `set_radio_protection` | `active` で802.11n保護を切り替え。2.4GHzで802.11nを含む規格のみ |

チャネル・帯域幅・出力・無線規格・拡張方向・保護の変更は番号0の2.4GHz、番号1の5GHzが対象です。2.4GHzの規格は `802.11b+g`、`802.11b+g+n`、`802.11n`、5GHzは `802.11a`、`802.11a+n`、`802.11a+n+ac`、`802.11n`、`802.11n+ac`、`802.11ac` です。規格やチャネルを変更すると帯域幅、拡張方向、保護設定も変わる場合があります。送信前に `after_proposed` 全体を確認してください。

ビームフォーミングとMU-MIMOは番号0と2.4GHzを除きます。以下は比較だけを行います。

```sh
python3 jcom_router.py screen ADVANCED_SETTING --router 192.168.1.1
python3 jcom_router.py preview-setting set_radio_channel --router 192.168.1.1 --interface-id 1 --channel 36
python3 jcom_router.py preview-setting set_radio_dtim --router 192.168.1.1 --interface-id 1 --dtim-interval 3
```

**無線接続が切れる可能性があります。** 承認後、無線の有効切替では有効状態だけをPOST、それ以外は選択帯域の無線設定をPUTします。送信は1回で、読み戻しでは帯域構成・動作モード・無線設定・SSID一覧を照合します。管理画面が続けて行うWi-Fi再起動は要求しません。読み戻しが一致しても実際の電波への反映は未確認です（`radio_effect_verified: false`）。

### ルーターとアクセスポイントの切り替え（実験機能・実機書込未検証）

`read_router_screen` の `OPERATION_MODE` で `panels.qmode_get` を確認します。`operation` が `router` または `ap` で、単体用の設定形式を確認できた場合だけ切り替えられます。メッシュ設定や接続情報がある場合、未知の項目がある場合、既に指定モードの場合は送信しません。

CLIの `get qmode_get` とMCPの `read_router_configuration`（`operation=qmode_get`）でも同じ内容を確認できます。2.1.5の動作モード画面で選択肢を確認できたのは単体のルーターとアクセスポイントです。共通コードには以下の値も定義されています。機器から返された場合のみ読み取り専用で表示します。

| `operation` | 役割 | 共通コードの `qmode` |
|---|---|---|
| `mesh master` | メッシュ親機 | `router` |
| `mesh slave` | メッシュ子機 | `extender` |
| `mesh ap` | メッシュアクセスポイント | `extender` |
| `mesh router` | メッシュルーター | `router` |
| `repeater` | 中継器 | `extender` |

これらのモードでは `standalone_form_supported` は常に偽です。`qmode_matches` は共通コードの値との一致を示し、項目がなければ `null` です。`configured_radios` は `mine` の無線番号と設定上の有効状態だけを返します。欠落や番号の重複、不明な形式は `null` です。実際の接続状態や対応機種は判定できません。SSID・パスワード・接続先は出力しません。単体ルーター限定のLAN・無線設定では、接続情報や未知の項目を含む構成も拒否します。

| 操作名 | 影響 |
|---|---|
| `switch_to_access_point` | ルーター機能が停止し、上位ルーターが必要になる可能性があります。 |
| `switch_to_router` | 他のルーターとDHCPが競合したり、二重NATになったりする可能性があります。 |

**管理IPの変更・通信断・再起動に備えて、現地で復旧できる環境でのみ使用してください。** HTTPSで `preview-setting` または `preview_router_setting` に操作名だけを指定します。既定はdry-runです。送信には `--enable-experimental-changes` に加え、起動時に `--enable-device-action` で切り替え先に対応する操作名を指定します。CLIでは `apply-setting` に `--confirm` と対話入力 `APPLY`、MCPでは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

機器・利用者・動作モード設定を再照合し、PUTを1回送信します。送信後に機器情報を1回取得し、機種・ファームウェア・機器識別情報が一致した場合だけ動作モードを1回読み戻します。`same_device` が false（別機器）または null（確認不能）なら読み戻しを中止し、`mode_matches` は null のままです。`operation_mode_observed` は送信時にエラーがなく、同じ機器の設定表示が期待どおりになったことを示します。実際の動作や通信復旧は未確認です。応答不明や設定の不一致は `operation_mode_uncertain` です。追加の再起動要求や再送は行いません。

### WAN 0のブリッジ切り替え（実験機能・実機書込未検証）

管理画面の共通コードでWANインターフェースを指定するPOSTを確認しました。この機種での利用可否は未確認です。本体の動作モードを変更する `switch_to_access_point` や `switch_to_router` とは別の操作です。専用の許可も別々です。

| 操作名 | 対象と影響 |
|---|---|
| `switch_wan_to_bridge` | WAN 0をブリッジに切り替えます。NATやファイアウォールの保護が外れ、端末が外部に直接接続される可能性があります。 |
| `switch_wan_to_router` | WAN 0をルーターモードに戻します。二重NATやDHCPの競合が起こる可能性があります。 |

**通信断や管理IP変更に備え、現地で復旧できる環境でのみ操作してください。** 本体が単体ルーターモードで、WAN 0だけが存在し、現在の `switchMode` が `router` または `bridge` と確認できる場合が対象です。既に指定状態の場合は送信しません。

既定はdry-runです。CLIは `preview-setting`、MCPは `preview_router_setting` に操作名だけを指定します。送信にはHTTPS、`--enable-experimental-changes`、起動時に操作名を指定する `--enable-device-action` が必要です。CLIは `apply-setting` で `--confirm` と対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

承認後に機器・利用者・本体モード・WAN一覧を再照合し、POSTを1回だけ送ります。送信後に同一機器と確認できた場合だけ本体モードとWAN一覧を読み戻し、正常応答があり対象のモードだけが変わった場合は `wan_connection_state_observed` を返します。回線の疎通や保護状態は未確認です。応答不明、IPの変化、接続状態の変化などは `wan_connection_uncertain` です。再送・追加の再起動は行いません。

### WAN 0の接続・切断（実験機能・実機書込未検証）

`connect_wan` はIPv4とIPv6の両方が未接続の場合に、`disconnect_wan` はどちらかが接続中の場合に使用します。管理画面と同じくIPv6の接続状態が省略された場合は未接続として扱い、表示値は `null` にします。単一のWAN 0、ルーターモード、HTTPSが対象です。**切断すると遠隔管理も途切れる可能性があります。** 現地で復旧できる環境に限ります。

`preview-setting` または `preview_router_setting` に操作名だけを指定します。既定はdry-runです。送信には `--enable-experimental-changes` と `--enable-device-action` による該当操作の指定が必要です。CLIは `apply-setting` で `--confirm` と対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

同一機器・利用者とWAN一覧を再照合し、POSTを1回送信します。WANの接続・切断・モード切替では送信後に機種・ファームウェア・機器識別情報を照合し、同じ機器ならWAN一覧を1回読み戻します。`same_device` が false（別機器）または null（確認不能）なら読み戻しを中止し、結果不明とします。`wan_connection_state_observed` は接続表示が指定状態になり、他の項目が一致したことを表します。外部への到達性は確認しません。IPの再取得、処理中、応答不明などは `wan_connection_uncertain` です。再送せず現地で状態を確認してください。

### 本体の再起動・初期化（実験機能・実機書込未検証）

**通信が切断されます。** `reboot_router` は本体の再起動を要求します。`factory_reset_router` は工場出荷時に戻す操作で、管理者・Wi-Fiの認証設定、ポート転送、DHCP予約などを失う可能性があります。現地で復旧できる所有者の検証環境に限ります。

- HTTPSで `preview-setting` または `preview_router_setting` に操作種別だけを指定します。既定はdry-runです。
- 送信には `--enable-experimental-changes` に加え、CLIの `apply-setting` またはMCP起動時に `--enable-device-action` で該当する操作名を指定します。通常の変更許可も有効になるため、専用プロセスで使い、終了後は停止してください。
- CLIはさらに `--confirm` と対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。機種、バージョン、機器識別情報と利用者を再照合します。
- POSTは1回だけです。既存セッションで機器情報を1回読み戻し、応答内のURLには接続しません。`device_action_response_received` は応答と同一機器への疎通を示すだけです。切断や応答不明は `device_action_uncertain` です。いずれも完了・復旧は未確認で、再送せず現地で確認してください。

### Wi-Fi停止予定の追加・編集（実験機能・実機書込未検証）

**予定時刻に無線接続が途切れる可能性があります。** ルーターの日時と現地での有線復旧手段を確認してください。共通コードの送信形式を使います。HGJ310V4での対応と実際の停止動作は未確認です。

`deactivation_get` の `settings.schedules` で既存の予定と番号を確認します。曜日が小文字の英語3文字の配列で、開始・終了が同日内の毎正時（00:00〜23:00）の場合に対応します。未知の形式、番号の重複、他の予定との時間の重複は拒否します。無効な予定も重複判定に含めます。

一覧が空の場合、最初の1件は比較専用です。既存の行と形式を照合できないため、`status: review` を返し、承認IDの発行や送信は行いません。承認時に一覧が空になった場合も送信しません。

1件だけ照合する場合はCLIで `python3 jcom_router.py get deactivation_get --rule-id 3 --router 192.168.1.1`、MCPで `read_router_configuration` に `{"operation":"deactivation_get","rule_id":3}` を指定します。`settings.schedule` は該当する予定、`exclusive_windows` はその予定だけが停止を指定している時間帯です。他の有効な予定と重なる時間を除き、全体または対象が無効なら空配列を返します。該当なしは `found=false`、一覧の形式や番号を確認できないときは `unavailable` です。

追加・編集・削除のプレビューで `weekly_hours.scheduled_added` は新たに停止する時間帯、`scheduled_removed` は停止予定から外れる時間帯です。例えば火曜の3時〜5時を4時〜6時に移すと、5時〜6時が追加され、3時〜4時が外れます。終了時刻は含みません。全体が無効なら両方とも空配列です。機器の設定上の比較で、実際の接続状態は確認しません。

`settings.weekly_hours` は有効な予定の曜日別の時間数（`configured_by_day`）と週合計（`configured_total`）を示します。重なる時間は1回だけ数えます。`scheduled_total` は停止予定全体が無効なら0、有効なら週合計と同じです。追加・編集・削除の比較では `weekly_hours.before` と `weekly_hours.after` を確認できます。例えば月曜と火曜の午前1時から3時までの予定だけが有効なら週4時間です。実際の通信断の長さは未確認です。

| 操作 | 指定内容 |
|---|---|
| `add_wifi_deactivation` | `active`、`days`、`start_time`、`end_time` で1件追加 |
| `edit_wifi_deactivation` | 既存の `rule_id` と上記4項目のうち変更する項目を1つ以上指定 |

例えば、予定番号3の曜日と時間帯を保ったままその予定だけを無効にする場合は、CLI では `preview-setting edit_wifi_deactivation --rule-id 3 --active off` に接続先を指定します。MCP の `preview_router_setting` には `{"kind":"edit_wifi_deactivation","rule_id":3,"active":false}` を渡します。終了時刻だけを変える場合は `active` の代わりに `end_time` を指定します。

省略した項目は読み取った予定から補い、`changed_fields` と `after_proposed` に実際の差分と送信予定の全項目を表示します。承認後に省略した項目や他の行が変わっていた場合も送信を中止します。

MCPの `preview_router_setting` に渡す例です。月曜と火曜の午前1時から3時の予定を無効な状態で追加する差分だけを確認します。

```json
{"kind":"add_wifi_deactivation","active":false,"days":["mon","tue"],"start_time":"01:00","end_time":"03:00"}
```

CLIでは `preview-setting` に操作名と `--active off --days mon tue --start-time 01:00 --end-time 03:00` を指定します。編集時は `--rule-id` も必要です。既定はdry-runです。停止予定全体の有効切替は未対応です。

送信にはHTTPS、`--enable-experimental-changes`、起動時の `--enable-device-action` で該当操作の指定が必要です。CLIでは `apply-setting` と `--confirm`、端末での `APPLY` 入力、MCPでは個別承認後に `apply_existing_change` で30秒以内の使い切りIDと `confirm=true` が必要です。機器・利用者・一覧全体を再照合し、追加はPOST、編集はPUTを1回送信します。読み戻しで他の予定や全体設定が変わった場合も結果不明とし、再送しません。

### 無線設定の初期化とWi-Fi復元要求（実験機能・実機書込未検証）

**有線接続と現地での復旧手段を確保してください。** 既定はdry-runです。HTTPSのルーターモードで、WPS受付中は操作できません。

| 操作 | 指定と影響 |
|---|---|
| `restore_radio_defaults` | `interface_id` で指定した1帯域の無線設定を初期値に戻す要求です。対象の無線接続が切れる可能性があります。 |
| `request_wifi_restore` | 共通コードのWi-Fi復元要求です。帯域番号やファイルは指定できません。機種対応、復元元、対象範囲、初期化との違いは未確認です。全帯域のSSIDやパスワードの変更、通信断、再起動の可能性があります。 |
| `reset_wifi_defaults` | 帯域番号は指定しません。Wi-Fi全体を初期化し、SSIDやパスワードが変わる可能性があります。管理画面では再起動の案内に進みます。本ツールから追加の再起動要求は送りません。 |

`preview-setting` または `preview_router_setting` で対象を確認します。送信には通常の `--enable-experimental-changes` に加えて、起動時の `--enable-device-action` で該当する操作名を指定します。本体の工場出荷時初期化やWi-Fi再起動の許可は流用できません。CLIでは `apply-setting` に `--confirm` と対話入力 `APPLY`、MCPでは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。

プレビューの `before.interfaces` は全帯域の現在の設定です。メインSSIDの有効状態（`primary_active`）、有効なゲスト番号（`active_guest_indices`）、その他のSSID数（`other_ssid_count`）を示します。単一帯域の初期化対象は `after_proposed.restore_defaults_on` で確認してください。初期値や復元後の接続状態は予測できません。

機器・利用者、帯域構成、動作モード、WPS状態、各帯域の無線設定とSSID一覧を再照合します。POSTは1回のみです。送信後は機種、ファームウェア、機器識別情報を照合します。`same_device` が false（別の機器）または null（確認不能）なら無線設定の比較を中止し、結果不明として扱います。

`request_wifi_restore` は `/wifi/restore` 専用です。送信後に同一機器か確認し、帯域構成・動作モード・WPS状態が同じで無線設定かSSID一覧に差分があれば `wifi_restore_change_observed`、それ以外や通信失敗は `wifi_restore_uncertain` とします。復元成功は判定できません。再送や `reset_wifi_defaults` への自動切替は行いません。

初期化の2操作では、読み戻しで対象内の差分だけを検出した場合は `wifi_defaults_change_observed`、対象外の変化・差分なし・通信断などは `wifi_defaults_uncertain` です。どちらも初期値との一致や復旧は未確認です。再送せず有線で確認してください。

### Wi-Fiだけの再起動（実験機能・実機未検証）

無線設定の変更では自動実行しません。対象のWi-Fi端末は一時的に切断され、管理画面やMCPとの通信が途切れる可能性があります。有線接続を推奨します。ルーター本体の再起動や設定の初期化は行いません。

次の例は対象の確認だけを行います。番号は `screen ADVANCED_SETTING` で確認してください。

```sh
python3 jcom_router.py preview-setting restart_wifi_interface --interface-id 1 --router 192.168.1.1
python3 jcom_router.py preview-setting restart_wifi_all --router 192.168.1.1
```

複数帯域を選んで影響だけを調べる場合は、CLIで `python3 jcom_router.py screen ADVANCED_SETTING --router 192.168.1.1 --restart-interfaces 0 2`、MCPでは `read_router_screen` に `{"screen":"ADVANCED_SETTING","restart_interfaces":[0,2]}` を指定します。例は3帯域の機器で先頭と3番目を選択します。実際の帯域番号は機器の一覧で確認してください。

`panels.restart_impact.targets` には各帯域の有効状態、メインSSIDの設定上の有効状態、有効なゲストSSID番号、その他のSSID件数を返します。SSID名やパスワードは表示しません。`unselected_interface_ids` は選択外の番号です。帯域自体が無効な場合もSSIDの保存設定を表示します。実際の切断や復旧は判定できません。WPS受付中、対象帯域がない場合、状態を確認できない場合は `unavailable` に `restart_impact` が入ります。

この照会は再起動要求を送らず、承認用IDも発行しません。管理画面には選択された帯域ごとに要求を送る処理があります。`restartIfList` の一括送信形式は未確認です。

この照会では端末一覧も1回取得します。`panels.restart_impact.connected_rows.selected` は選択した帯域ごとに接続中の行数をメイン（`primary`）、ゲスト（`guest`）、種別不明（`unknown`）に分けます。帯域名は完全一致で照合します。例えば `5gl` と `5gh` は `5g` に合算しません。一覧全体で有線と判定できず、どの帯域とも一致しない接続行は `unmatched_connected`、接続状態が不明な行は `unknown_status` に示します。端末一覧を取得できない場合は `connected_rows` が `null` になります。端末名・アドレスは返しません。

単一帯域・全帯域のプレビューでも `after_proposed.restart_interfaces` に対象ごとの無線の有効状態（`active`）、メインSSIDの有効状態（`primary_active`）、有効なゲスト番号（`active_guest_indices`）、その他のSSID数（`other_ssid_count`）を表示します。接続状況は別途 `before.connected_rows` に上記と同じ形式で集計します。取得できない場合は `null` です。MCPの承認時に集計値や取得可否が変わると送信を中止します。対象帯域では接続中の端末ID・MACアドレスとネットワーク種別を照合し、同数でも入れ替わりを検出した場合は中止します。承認用に保持するのは照合用のダイジェストだけです。帯域や識別情報が不明な端末の入れ替わり、再接続の可否は判定できません。対象の番号0がメインSSIDであることと有効状態を確認できない場合は承認に進めません。

MCPの `preview_router_setting` では、単一帯域なら `{"kind":"restart_wifi_interface","interface_id":1}`、全帯域なら `{"kind":"restart_wifi_all"}` を指定します。任意の複数帯域をまとめて再起動する操作は未対応です。ルーターモードに限り、WPS受付中や対象の有効状態が確認できない場合は中止します。

既定はdry-runです。実験的変更のオプトインと30秒以内の個別承認が必要です。送信前に帯域構成・動作モード・WPS状態・無線設定・SSID一覧を再照合します。全帯域でも要求はPOST 1回です。応答が失われても状態を一度読み戻し、再送しません。

`wifi_restart_response_received` は応答を受信し、確認した設定が一致したことを示します。再起動や端末の再接続は確認できません（`restart_verified=false`）。エラー・設定不一致・読み戻し失敗時は `wifi_restart_uncertain` を返します。手動で接続状態を確認してください。

### ファイアウォール

登録ルールをポートで絞る場合は、CLI で `python3 jcom_router.py screen FIREWALL --router 192.168.1.1 --port 443 --protocol TCP`、MCP で `read_router_screen` に `{"screen":"FIREWALL","port":443,"protocol":"TCP"}` を指定します。番号は1〜65535、プロトコルは TCP または UDP です。対象ポートへの接続や設定変更は行いません。

`panels.ipv4` と `panels.ipv6` に保存された有効状態（`active`）、選択中の保護レベル（`level`）、そのレベルの一致行（`matches`）を返します。無効な場合も登録内容を照合します。`TCP/UDP` は両方に一致します。ポートが 0/0 の行や `BOTH` など、一致を確定できない候補は `unknown_count` に数えます。一覧自体を確認できない場合は `unavailable` に取得操作名を記載します。共通設定や個別遮断を含めた通信可否は判定できません。

ポート指定時は `panels.ipv4.level_comparison` で、保護レベルを切り替えずに `high`、`medium`、`low`、`advanced` の登録内容を比較できます。例えば `level_comparison.high.matches` は高レベルで一致した行です。各レベルの `unknown_count` は判定できない候補の件数です。比較欄に削除用のIDは表示しません。IPv6は共通のルール一覧を使います。

- レベルの値が `null` なら一覧が不明です。`matches: []` かつ `unknown_count: 0` なら登録内容に該当行はありません。
- 選択中のIPv4一覧が欠けていても他のレベルを取得できた場合、比較欄は残し、選択中の `matches` と `unknown_count` を `null` にして `unavailable` に `firewall_ipv4_get` を記載します。

CLI の `screen FIREWALL` または MCP の `read_router_screen`（`screen=FIREWALL`）で、`panels.firewall_ipv4_get` と `panels.firewall_ipv6_get` を確認できます。

`level_policy` は選択レベルに対する管理画面の説明です。`lan_to_wan` は外向き、`wan_to_lan` は内向きです。`active=false` でも表示されます。実際の通信可否は検証していません。

| 値 | 方針 |
|---|---|
| `allow_all` | すべて許可 |
| `allow_listed_services` | 一覧のサービスを許可 |
| `ids_block_unrelated` | 侵入検知（IDS）と既存の通信に関連しない通信の遮断 |
| `ids_block_listed_services` | IDSと一覧のサービスの遮断 |
| `ids_optional_blocks` | IDSと個別に選択した項目の遮断 |

`level_comparison` で設定を変更せずに各レベルの方針を比較できます。IPv4は `high`、`medium`、`low`、`advanced` の各項目に `rules` も表示します。例えば `level_comparison.high.rules` で高レベルの一覧を確認できます。比較欄には削除用のIDを含めません。IPv6の `default` と `advanced` は方針のみを比較し、ルールは共通の `selected_rules` を参照します。比較のための追加通信はありません。

`selected_rules` はIPv4では選択レベルの一覧、IPv6では共通の一覧です。レベル変更のプレビューでは変更案に対応する一覧を表示します。一覧がない場合は `null`、0件なら `[]` です。

- 各行には `protocol` と `ports`（開始・終了の順）を表示します。判別できない値は `null`、IPv4のポート欄が「–」の場合は `[]` です。
- IPv4ではサービス名・プロトコル・ポート範囲が常設転送の定義済みサービスと一致する場合だけ、`service_preset` に定義名を表示します。自由入力の文字列やアドレスは表示しません。IPv4の `advanced` では全レベルを通じて有効なIDが重複なく揃う場合だけ、各行に `rule_id` を表示します。

MCPの `preview_router_setting` で `kind` に `set_firewall_ipv4` または `set_firewall_ipv6` を指定し、次のうち1項目だけを比較します。

| 操作 | 引数と条件 |
|---|---|
| 有効切替 | `active`（真偽値）。無効化すると対象のIPバージョンの保護が失われます |
| 保護レベル | 有効時のみ。IPv4の `level` は `high`、`medium`、`low`、`advanced`、IPv6は `default`、`advanced` |
| 個別遮断 | 有効かつ `advanced` で取得済みの項目に限定。`block` は両方で `HTTP`、`ICMP`、`P2P`、`IDENT`、`Multicast`、IPv4ではさらに `ipSpoofing`、`ipFlood` に対応。`blocked` は遮断・対策を有効にするかどうかの真偽値 |

```sh
python3 jcom_router.py preview-setting set_firewall_ipv4 --router 192.168.1.1 --level high
python3 jcom_router.py preview-setting set_firewall_ipv6 --router 192.168.1.1 --block HTTP --blocked on
```

マルチキャスト遮断（`Multicast`）、IP偽装対策（`ipSpoofing`）、フラッド対策（`ipFlood`）は管理画面の共通コードに更新処理があります。実機での表示と効果は未確認です。マルチキャスト遮断は機器検出や映像配信に影響する場合があります。攻撃対策の解除は保護を弱める可能性があります。

変更によって通信の遮断や外部からの接続許可が生じる可能性があります。実機書き込みは未検証です。管理画面と同じくルール一覧はPUTから除外し、承認時と送信後には一覧を含む設定全体を照合します。承認待ちの間はルール一覧の原文を保持しません。PUTは1回で、通信失敗やエラー応答があれば読み戻しが一致しても結果不明とし、再送しません。共通設定の変更とIPv4の個別ルール追加は未対応です。

#### IPv4の詳細ルールを1件削除（実験機能・実機書込未検証）

管理画面の共通コードで、IDを指定したDELETEの送信形式を確認しました。実機での利用可否は未確認です。**削除によって通信が遮断されたり、外部からの接続が許可されたりする可能性があります。** 管理画面の対象と `FIREWALL` の `panels.firewall_ipv4_get.advanced_rule_ids` を照合してください。全保護レベルのルール番号が一意に確認できた場合だけ、詳細ルールの番号を表示します。

CLIの `preview-setting delete_firewall_ipv4_rule` では `--rule-id`、MCPの `preview_router_setting` では `kind=delete_firewall_ipv4_rule` と `rule_id` を指定します。IPv4ファイアウォールが有効かつ `advanced` の場合に限ります。保護レベルの変更や一括削除は行いません。

既定はdry-runです。HTTPSで `--enable-experimental-changes` と `--enable-device-action delete_firewall_ipv4_rule` を指定し、CLIでは `apply-setting` に `--confirm` と対話入力 `APPLY`、MCPでは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。承認後に機器・利用者・IPv4設定全体を再照合し、DELETEを1回だけ送信します。読み戻しで指定したルールだけが消えたか確認します。応答不明や他の差分があれば再送せず管理画面で確認してください。

### IP・ポートフィルター

管理画面コードに個別ルールの操作があります。管理者メニューA・Bでの表示と実機書き込みは未確認です。`read_router_configuration` の `port_ipfiltering_list` でモードとルールID、ポート範囲を確認します。IPとルール名は出力しません。管理画面で対象を照合できない場合は適用しないでください。

| `preview_router_setting` の kind | 必須引数 |
|---|---|
| `add_ip_filter` | rule_name（半角英数字・下線・ハイフンの1〜32文字）と通信条件。有効で追加 |
| `edit_ip_filter` | `rule_id` と変更する通信条件を1項目以上。名前・有効状態・省略した条件を維持 |
| `rename_ip_filter` | rule_id と rule_name（追加時と同じ文字制限）。名前だけを変更し、通信条件と有効状態を維持 |
| `set_ip_filter` | rule_id, active（真偽値） |
| `delete_ip_filter` | rule_id |

例えば、ルール3の宛先ポートの終了番号だけを95にする場合、MCPの `preview_router_setting` に `{"kind":"edit_ip_filter","rule_id":3,"destination_end":95}` を渡します。非表示のIPを再入力する必要はありません。`changed_fields` で変更項目、`changed_address_fields` でアドレスを変更する側を確認できます。省略した条件を含めて範囲と重複を判定します。

既定はdry-runです。承認後にルール一覧やLANのアドレス・サブネットが変わっていれば送信しません。編集時は対象ルールを1回だけPUTし、一覧とLANを読み戻します。照合できない場合は結果不明として再送しません。

名前変更のプレビューは `name_changed` で差分を示します。他のルールと大文字・小文字だけが異なる名前も拒否します。既存の通信条件も再確認するため、LAN範囲外や重複がある場合は名前変更もできません。

通信条件には `protocol`（TCP、UDP、TCP/UDP）、`source_ipv4`、`source_start`、`source_end`、`destination_ipv4`、`destination_start`、`destination_end` を指定します。少なくとも片側はLAN内の端末IPv4が必要です。片側の `0.0.0.0` やポート両端の0は範囲を限定しない条件として重複判定します。モードが不明な場合は送信しません。全体モードの変更は未対応です。

```sh
python3 jcom_router.py preview-setting edit_ip_filter --router 192.168.1.1 --rule-id 3 --destination-end 95
python3 jcom_router.py preview-setting rename_ip_filter --router 192.168.1.1 --rule-id 3 --rule-name demo
python3 jcom_router.py preview-setting add_ip_filter --router 192.168.1.1 --rule-name demo --protocol TCP --source-ipv4 192.168.1.20 --source-start 50000 --source-end 50000 --destination-ipv4 192.168.1.21 --destination-start 80 --destination-end 80
```

### WAN側のIPv4、DNS、MACクローン

CLI の `screen INTERNET_SETTING` と MCP の `read_router_screen` では、単一のWAN 0を識別できる場合に `panels.wan_get.wan0_switch_mode` で `router` または `bridge` を確認できます。不明な場合は省略します。本体の動作モードとは別の設定です。ルーターモードの単一WANで接続状態を確認できる場合に `panels.wan_get.wan0_connectivity` を表示します。IPv6の接続情報がない場合は `ipv6` が `null` になります。外部への疎通は検査しません。

`read_router_screen` の `INTERNET_SETTING` で `panels.wan_summary` にWAN 0の接続方式、IPv4の有効状態、DNS自動取得とMACクローンの有効状態を表示します。ルーターモードのみが対象です。プレビューではIPやMACの値を伏せ、変更項目を `changed_fields` に表示します。

- 固定IPでは `static_prefix_length` と `gateway_in_subnet` で、プレフィックス長とゲートウェイが同じサブネットに属するかを確認できます。動的IPでは保存済みの固定値を表示しません。
- 手動DNSでは `manual_dns_count` が重複を除いた設定数です。判定できない項目は `null` です。
- WAN詳細またはMACクローンの片方だけ取得できた場合、取得できた項目を表示し、失敗した操作を `unavailable` に記載します。変更前の照合には両方が必要です。

| `preview_router_setting` の kind | 引数と動作 |
|---|---|
| `set_wan_dns` | `primary_dns` と `secondary_dns` を指定。手動DNS設定済みなら片方だけ指定でき、省略側は維持。副DNSを使わない場合は `0.0.0.0` |
| `use_automatic_dns` | 追加引数なし。動的IPでのみDNS自動取得に変更 |
| `set_wan_static` | `wan_address`、`wan_subnet`（ドット区切りのマスク）、`wan_gateway` と手動DNSの2項目を指定。固定IPかつ手動DNS設定済みなら1項目以上を指定し、残りは維持。LANとの重複を拒否 |
| `set_wan_dynamic` | 追加引数なし。既存のDNS方式を維持して動的IPに変更 |
| `set_wan_mac_clone` | `lan_ipv4` で接続中のLAN端末を1台指定し、そのMACをWAN側で使用。任意のMACの直接指定は不可 |
| `disable_wan_mac_clone` | 追加引数なし。登録済みのMACを残して無効化 |

次は説明用アドレスでの比較例です。MACクローンの比較には実際に接続中の端末が必要です。

```sh
python3 jcom_router.py preview-setting set_wan_dns --router 192.168.1.1 --primary-dns 192.0.2.10 --secondary-dns 0.0.0.0
python3 jcom_router.py preview-setting set_wan_mac_clone --router 192.168.1.1 --target 192.168.1.20
```

**通信断や名前解決停止のリスクがあり、実機書き込みは未検証です。** 既定は比較のみです。実験機能の有効化と明示承認後、WAN 0・MACクローン・LANの状態を再確認します。管理画面では2つの設定を別々に送信します。ここではIPv4・DNS操作なら `dynamicIp` を除くWAN 0の設定、MACクローン操作なら有効状態とMACだけを1回PUTします。端末を指定した場合は送信直前にも接続状態・端末ID・MACを照合します。単独送信の受理は未確認です。読み戻しでは動的な取得情報も比較し、差異や通信断があれば結果不明として再送しません。

### IPv6の有効・無効

管理画面の共通コードで、有効状態だけを切り替える場合の送信形式を確認しました。機種ごとのスイッチ表示と実機書き込みは未検証です。**再起動や通信断の可能性があります。** 現地で復旧できる環境に限ります。

CLIでの比較例は `python3 jcom_router.py preview-setting set_ipv6_active --router 192.168.1.1 --active off` です。MCPでは `preview_router_setting` に `{"kind":"set_ipv6_active","active":false}` を渡します。単一のWAN 0で方式がdhcpv6またはstaticの場合に限り、パススルー中は拒否します。

既定は比較のみです。適用にはHTTPS、`--enable-experimental-changes --enable-device-action set_ipv6_active` と個別承認が必要です。CLIは `apply-setting` で `--confirm` と対話確認、MCPは30秒以内に同一セッションの `apply_existing_change` でプレビューIDと `confirm=true` を指定します。WAN・LANの再照合後、`/network/ipv6` に `active` だけを1回PUTします。応答の失敗や読み戻しで対象外の差分があれば結果不明とし、再送や再起動要求は行いません。

### IPv6の状態確認とLAN側の設定

`read_router_screen` の `IPV6` で `panels.ipv6_summary` にWAN側とLAN側の方式を表示します。CLIでは `screen IPV6` を使用します。取得できた場合はDNS自動取得（`automatic_dns`）、プレフィックス委任の要求（`request_pd`）、WAN・LANのプレフィックス長（`wan_prefix_length`、`lan_prefix_length`）も表示します。項目の省略は無効を意味しません。DHCPv6の場合は配布範囲の末尾1バイトとアドレス数も確認できます。完全なアドレスは表示しません。

`wan_address_states` はWANアドレス、ゲートウェイ、DNSサーバー2件、`lan_address_states` はLANアドレス、リンクローカルアドレス、プレフィックスの取得できた項目を示します。空欄は `empty`、未指定アドレスは `unspecified`、形式不明は `invalid` です。ほかは `link_local`、`unique_local`、`loopback`、`multicast`、`other_ipv6` に分類します。設定値の分類だけで、到達性やDNS応答は検査しません。

DHCPv6では `router_in_pool` が `true` なら設定上の配布範囲にルーター自身のIPv6アドレスが含まれ、`false` なら範囲外です。プレフィックスとルーターのアドレスを照合できない場合は `null` です。配布範囲の開始・終了を含め、IPv6アドレス全体で比較します。実際のリースやほかの端末との重複は判定しません。

接続端末のIPv6アドレスと設定上の配布範囲を照合するには、CLIで `python3 jcom_router.py screen IPV6 --router 192.168.1.1 --target 192.168.1.20`、MCPで `read_router_screen` に `{"screen":"IPV6","lan_ipv4":"192.168.1.20"}` を指定します。IPv4は例です。対象指定時に限り、2.1.5の端末一覧を追加で読み取ります。

`panels.target_summary` の `address_count` は同じIPv6アドレスをまとめた件数、`address_states` は種類別の内訳、`in_pool_count` は配布範囲内の件数です。DHCPv6以外の方式やプレフィックスの照合不能時は範囲内件数が `null` です。端末のIPv6欄が空なら0件、欄の欠落・不正な値・端末の重複時は `unavailable` に `target_summary` が入ります。アドレス自体は表示しません。範囲内でもDHCPv6で取得した証明にはなりません（`lease_verified: false`）。

管理画面の配布範囲欄に合わせ、末尾が `::` のプレフィックスと、16進数の区画を7つ並べたプレフィックスに対応します。例として `2001:db8::` と `2001:db8:0:0:0:0:0` は同じ範囲を表します。送信時は元の表記を維持し、配布先の組み立てが曖昧な形式では範囲を変更しません。保存済みの2.1.5の画面コードではWAN側のDNSは表示欄で、LAN側のIPv6アドレスとプレフィックス長は入力無効です。WAN方式を変更する関数はありますが、画面からの呼び出しは確認できません。これらの変更には対応していません。

| `preview_router_setting` の kind | 引数と条件 |
|---|---|
| `set_ipv6_lan_mode` | `lan_mode` は dhcpv6、slaac、stateless、off。offはLAN側だけを無効化します |
| `enable_dhcpv6_with_pool` | LAN側が無効・SLAAC・ステートレスのとき、DHCPv6への切替と配布範囲を同時に指定。HTTPSで `start_byte` と `end_byte` に16進数2桁を指定します |
| `set_dhcpv6_pool` | `start_byte` と `end_byte` の片方または両方を16進数2桁の文字列で指定します。例えば `{"kind":"set_dhcpv6_pool","end_byte":"fe"}` は開始値を維持します。管理画面と同じく既存範囲の上位部分を維持します。現在のLAN側がDHCPv6のときだけ指定できます |

```sh
python3 jcom_router.py screen IPV6 --router 192.168.1.1
python3 jcom_router.py preview-setting set_ipv6_lan_mode --router 192.168.1.1 --lan-mode slaac
python3 jcom_router.py preview-setting enable_dhcpv6_with_pool --router 192.168.1.1 --start-byte 10 --end-byte fe
python3 jcom_router.py preview-setting set_dhcpv6_pool --router 192.168.1.1 --start-byte 10 --end-byte fe
```

MCPで切替と配布範囲をまとめて比較するときは `preview_router_setting` に `{"kind":"enable_dhcpv6_with_pool","start_byte":"10","end_byte":"fe"}` を渡します。既定はdry-runです。管理画面と同じく開始・終了それぞれの上位1バイトを保持します。保存済みの範囲が読めない場合は推測しません。DHCPv6への切替時と既存の配布範囲の編集時はプレフィックスがグローバルユニキャスト（2000::/3）またはULA（fc00::/7）の範囲内で、長さが112以下、ルーター自身が同じネットワーク内かつ配布範囲外であることを確認します。他のDHCPv6サーバーや固定アドレスとの競合は検出できません。

**適用時に再起動や通信断が発生する可能性があります。実機書き込みは未検証です。** 単一のWAN 0でIPv6が有効で設定形式を確認できる場合に限ります。パススルー中は変更しません。管理画面はWANとLANのIPv6設定をまとめて送信します。承認後は両方を再照合し、PUTは1回のみです。送信応答が失われた場合は読み戻しが一致しても結果不明です。読み戻しで他の項目や表記が変わった場合も結果不明とし、自動再送や再起動要求は行いません。

### LANのDHCPサーバーとサブネット

`read_router_screen` の `LANSETTING` で `lan_get.dhcp_summary` を確認します。配布範囲の両端はネットワークアドレスからの差で表示します。例えば /24 のネットワークで開始位置が10なら、開始IPの末尾は10です。

| `preview_router_setting` の kind | 引数と条件 |
|---|---|
| `expand_lan_subnet` | `lan_prefix` に現在より短い8または16を指定。ルーターのIPv4アドレスとDHCP配布範囲は維持 |
| `narrow_lan_subnet` | `lan_prefix` に現在より長いプレフィックス長（16または24）を指定。ルーターのIPv4アドレスと配布範囲は固定 |
| `expand_lan_subnet_and_pool` | `lan_prefix`（8または16）、`pool_start`、`pool_end` を指定。ルーターのIPv4を維持し、サブネットと配布範囲を1回のPUTで同時に拡大します |
| `narrow_lan_subnet_and_pool` | `lan_prefix`（16または24）、`pool_start`、`pool_end` をすべて指定。ルーターのIPv4アドレスを維持し、サブネットと配布範囲を1回のPUTで同時に縮小します |
| `set_dhcp_pool` | `pool_start` と `pool_end` の片方または両方に同一LAN内のIPv4を指定。省略した側は現在値を維持します。ルーター自身を含めません。同じ第3オクテットでは末尾の差が32以上必要です |
| `set_dhcp_lease` | `lease_minutes` に5〜1440分の整数を指定。送信時は秒に換算します |
| `set_dhcp_active` | `active`（真偽値）で有効・無効を切り替えます。無効な間は配布範囲と時間を編集できません |

```sh
python3 jcom_router.py screen LANSETTING --router 192.168.1.1
python3 jcom_router.py preview-setting set_dhcp_lease --router 192.168.1.1 --lease-minutes 60
python3 jcom_router.py preview-setting set_dhcp_pool --router 192.168.1.1 --pool-start 192.168.1.10 --pool-end 192.168.1.200
```

**実機書き込みは未検証です。** DHCPを無効にすると、端末が再接続や更新時にアドレスを取得できなくなる場合があります。有効化前に他のDHCPサーバーの有無を確認してください。配布範囲変更と有効化では、予約が範囲外になる場合や、接続端末・常設転送先・UPnP転送先が範囲の内外を移る場合に中止します。一覧にない固定IPとの競合は検出できません。

配布範囲の変更とDHCPの有効化では、送信後も予約・接続端末・常設転送先・UPnP転送先の関連付けを照合します。不一致や取得失敗は結果不明として再送しません。

管理画面に合わせてIPv4設定全体と `ipv6: null` を送信し、読み戻しではIPv6を含むLAN全体を照合します。未知のIPv4項目があれば送信しません。以下の専用操作を除き、ルーターのLANアドレスは維持します。再起動要求は送りません。

**ルーターのLAN側IPv4変更（実験機能・実機書き込み未検証）** は、同じサブネット内でルーターのアドレスだけを変更します。例として現在のルーターが `10.2.3.1/24`、配布範囲が末尾10〜200の場合、CLIの比較は `python3 jcom_router.py preview-setting change_lan_router_address --router 10.2.3.1 --router-ipv4 10.2.3.2`、MCPの `preview_router_setting` は `{"kind":"change_lan_router_address","router_ipv4":"10.2.3.2"}` です。`router_offset` はネットワーク先頭からの差で、この例では1から2に変わります。

DHCP有効、DMZ無効のルーターモードに限ります。配布範囲内、末尾0・255、既存端末（切断中を含む）・予約・転送先との重複を拒否します。一覧にない固定IPや古いリースは判定できません。**管理接続や端末の通信が切れる可能性があります。** 現地での復旧手段と固定設定の端末のゲートウェイ変更方法を確認してください。

既定はdry-runです。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action change_lan_router_address` と個別の明示承認が必要です。MCPの承認IDは30秒間、1回だけ有効です。LAN設定を1回PUTし、元の接続先で機器識別情報、LAN設定と関連一覧を照合します。失敗や不一致は結果不明として再送しません。管理画面が保存後に要求する再起動は行いません。読み戻しが一致しても新しいアドレスへの接続は未確認（`new_address_verified=false`）です。

**別サブネットへの移行（実験機能・実機書き込み未検証）** では `migrate_lan_subnet` を使います。管理画面のLANフォームと同じく、ルーターのIPv4、マスク、DHCP配布範囲を1回のPUTで保存します。入力ミスを避けるため配布範囲の両端も明示します。リース時間は維持します。

現在のLANが `10.2.3.0/24` の場合の比較例です。CLIでは接続先に現在のアドレスを指定します。

```sh
python3 jcom_router.py preview-setting migrate_lan_subnet --router 10.2.3.1 --router-ipv4 172.20.3.1 --lan-prefix 16 --pool-start 172.20.3.10 --pool-end 172.20.3.110
```

MCPでは `preview_router_setting` に `{"kind":"migrate_lan_subnet","router_ipv4":"172.20.3.1","lan_prefix":16,"pool_start":"172.20.3.10","pool_end":"172.20.3.110"}` を渡します。移行先は10系の /8・/16・/24、172.16〜31系の /16・/24、192.168系の /24 で、現在のLANと重ならない範囲に限ります。

**移行前の影響確認**では、予約、常設転送、UPnP転送、現在のDHCP配布範囲外の端末がある場合に、`status: review` と `impact.blocked_by` を返します。`impact.row_counts` は各一覧の行数と配布範囲外の端末行数（`outside_current_pool`）です。無効な登録や同じ端末を指す複数のルールも数えます。設定を自動で移動・削除することはありません。

WAN一覧と詳細で接続中の動的IPv4を確認できる場合、移行とLAN拡大（配布範囲の同時拡大を含む）は比較のみです。`dynamic_wan_lease_unverified` は現在のWAN割り当てと変更後のLANの重複を判定できないことを示します。保存されている固定IP欄は代用しません。`review` では承認IDを発行せず、明示承認があっても送信しません。一覧の取得失敗や不整合などで比較自体ができないこともあります。

実際の移行にはDHCP有効、DMZ無効のルーターモードで、接続中の単一固定IPv4 WANと手動DNSが必要です。移行先がWANやそのDNSと重なる場合、静的IPv4経路・予約・常設転送・UPnP転送がある場合、現在の配布範囲外に端末がある場合は拒否します。範囲内でも固定IPや古いリースの可能性があります。VPNや上流網との重複、端末の再接続、現地での復旧手段を事前に確認してください。

既定はdry-runです。HTTPSと実験機能に加え、専用の `--enable-device-action migrate_lan_subnet` と30秒以内の個別承認が必要です。元の接続先で機器と設定を読み戻し、関連一覧の変化や通信断は結果不明とします。再送、再起動、新アドレスへの接続は行いません。設定が一致しても移行後の疎通は未確認です。

サブネット縮小の比較例はCLIの `preview-setting narrow_lan_subnet --lan-prefix 24` に接続先を指定するか、MCPの `preview_router_setting` に `{"kind":"narrow_lan_subnet","lan_prefix":24}` を渡します。HTTPSのルーターモード、DHCP有効、DMZ無効が条件です。管理画面のマスク選択肢と私設アドレス範囲に合わせ、10系の /8 から /16・/24、10系と172.16〜31系の /16 から /24 に限ります。既存の /24 は変更できません。

現在の配布範囲が新しいサブネットに収まらないときは、同じ縮小条件で両方を一度に変更できます。例えば現在の配布範囲が `10.2.3.10` から `10.2.4.200`、ルーターが `10.2.3.1/16` なら、CLIでは `preview-setting narrow_lan_subnet_and_pool --lan-prefix 24 --pool-start 10.2.3.10 --pool-end 10.2.3.200` に接続先を指定します。MCPの比較例は `{"kind":"narrow_lan_subnet_and_pool","lan_prefix":24,"pool_start":"10.2.3.10","pool_end":"10.2.3.200"}` です。配布範囲は現在の内側に縮小する場合に限り、切断中を含む端末、予約、転送先が配布範囲から外れる場合も拒否します。

サブネット拡大の比較はCLIの `preview-setting expand_lan_subnet --lan-prefix 16` に接続先を指定するか、MCPの `preview_router_setting` に `{"kind":"expand_lan_subnet","lan_prefix":16}` を渡します。10系では /24 から /16・/8、/16 から /8、172.16〜31系では /24 から /16 に限ります。192.168系の拡大には対応しません。

拡大には縮小と同じHTTPS・ルーターモード・DHCP有効・DMZ無効の条件に加え、接続中の単一WANの固定IPv4と手動DNS、空の静的IPv4経路一覧が必要です。WANとそのDNSが拡大後のLANに重なる場合、現在の範囲外に端末や転送先が残っている場合、照会結果が不明な場合は中止します。拡大した範囲への通信はLAN側に向かうため、機器から見えないVPNや上流ネットワークと重複しないか確認してください。`expand_lan_subnet` ではDHCPで配布するアドレス数は増えません。

配布範囲も広げる場合は `expand_lan_subnet_and_pool` を使います。現在の配布範囲をすべて含み、新たな配布範囲に切断中を含む端末・予約・転送先が記録されていない場合に限ります。一覧にない固定IPとの競合は検出できません。例えばルーターが `10.2.3.1/24`、配布範囲が `10.2.3.10`〜`10.2.3.200` なら、次の例で /16 への拡大と配布数の191件から447件への増加を比較できます。

```sh
python3 jcom_router.py preview-setting expand_lan_subnet_and_pool --router 10.2.3.1 --lan-prefix 16 --pool-start 10.2.3.10 --pool-end 10.2.4.200
```

MCPの `preview_router_setting` には `{"kind":"expand_lan_subnet_and_pool","lan_prefix":16,"pool_start":"10.2.3.10","pool_end":"10.2.4.200"}` を指定します。

**管理端末が接続できなくなる可能性があります。** 適用前に新しい範囲での接続手段を確認してください。切断中を含む端末一覧、予約、常設転送、UPnP転送のアドレスを照合し、範囲外・不明なら送信しません。予約は配布範囲内に限ります。一覧にない固定IP端末や更新前のリースは保護できません。既定はdry-runです。明示承認後に再照合してPUTを1回だけ送り、関連一覧まで読み戻します。応答が途切れた場合や一覧の変動がある場合は結果不明とし、再送しません。実機書き込みは未検証です。

### 動的DNS（DDNS、実験機能・実機書込未検証）

`screen DDNS` または `read_router_screen` に `{"screen":"DDNS"}` を指定すると、`ddns_get` に有効状態とルーターが報告した接続状態を表示します。接続状態が不明な場合は `null` です。登録先のホスト名、ユーザー名、パスワード、トークンは出力しません。

```sh
python3 jcom_router.py screen DDNS --router 192.168.1.1
python3 jcom_router.py preview-setting set_ddns_active --active off --router 192.168.1.1
```

MCPでは `preview_router_setting` に `{"kind":"set_ddns_active","active":false}` を渡します。有効化は `true`（CLIでは `on`）です。有効化によりルーターから登録済みの外部サービスへIPアドレスが通知される場合があります。無効化するとホスト名で接続できなくなる場合があります。

既定はdry-runです。プレビューと適用はHTTPS接続に限ります。初期設定は未登録と判断できる場合に限定します。既存の設定を維持するため、必要項目の欠落、既知の伏せ字、未対応形式があれば中止します。管理画面で登録先を確認し、個別に承認してください。

有効な既存設定のホスト名だけを変更するには、CLIまたはMCPの起動前にローカルの `JCOM_DDNS_HOSTNAME` に登録先の新しい名前を設定します。CLIでは `preview-setting set_ddns_hostname` に接続先を指定し、MCPでは `preview_router_setting` に `{"kind":"set_ddns_hostname"}` を渡します。名前を引数で渡したり、比較結果に表示したりはできません。承認前にローカルで名前と登録先を確認してください。

ホスト名は英数字・ハイフン・区切りのドットで計1〜32文字、英字を1文字以上含み、各部分の先頭と末尾は英数字に限ります。管理画面のサービス番号2・3はドットなしに限ります。大文字小文字だけの差は変更なしとします。適用には `--enable-experimental-changes` と `--enable-device-action set_ddns_hostname` が必要です。CLIは `apply-setting` に `--confirm` と対話確認、MCPは30秒以内に `apply_existing_change` に使い捨てIDと `confirm=true` を指定します。ルーターから登録先にIPアドレスが通知され、旧ホスト名で接続できなくなる可能性があります。実機書き込みは未検証です。

#### 未登録のDDNSを初期設定する（実験機能・実機書き込み未検証）

`setup_ddns` は登録先を設定し、同時にDDNSを有効にします。登録先へIPアドレスが通知される場合があります。事業者側のアカウント作成は行いません。管理画面のコードではサービス番号が負の場合に番号3を補います。このツールでは番号を自動選択しません。未登録時の実機応答は未確認のため、次の条件をすべて満たす場合に限定します。

- DDNSが無効で、現在のサービス番号が負の整数です。
- ホスト名、ユーザー名、パスワード、トークンの全項目が存在し、どれも空文字列または `null` です。既存の登録を停止しただけの場合や伏せ字がある場合は中止します。

所有者がローカルで `JCOM_DDNS_NEW_PROVIDER`、`JCOM_DDNS_NEW_PROVIDER_NAME`、`JCOM_DDNS_NEW_TARGET` に登録先の番号、表示名、完全なホスト名を指定します。番号ごとのホスト名と認証欄は次節の表と同じです。番号0・1では `JCOM_DDNS_NEW_USER` も指定します。番号0・1・2のキーチェーンはサービス名を `jcom-router-ddns-0`、`jcom-router-ddns-1`、`jcom-router-ddns-2` の該当するもの、アカウント名を初期設定専用の `setup` にします。番号3ではキーチェーンのDDNS認証項目を使いません。

CLIの比較は `python3 jcom_router.py preview-setting setup_ddns --router 192.168.1.1`、MCPは `preview_router_setting` に `{"kind":"setup_ddns"}` を渡します。登録先の番号と有効化を確認してください。適用時は `--enable-experimental-changes` と `--enable-device-action setup_ddns` が必要です。CLIは `apply-setting` と `--confirm` で端末から再確認し、MCPは30秒以内に `apply_existing_change` にプレビューIDと `confirm: true` を渡します。設定と有効状態の読み戻しが一致しても外部DNSの更新は未確認です。結果不明時は再送せず管理画面で確認してください。

#### 既存DDNSのサービスを切り替える（実験機能・実機書き込み未検証）

`switch_ddns_provider` は有効な既存DDNS設定を別の登録先に切り替えます。旧サービスの更新が停止し、新しいサービスへIPアドレスが通知される可能性があります。事業者側でのアカウント作成や解約は行いません。旧設定の復旧手段を確保してください。

所有者がローカルで、現在の番号を `JCOM_DDNS_PROVIDER`、現在の完全なホスト名を `JCOM_DDNS_TARGET` に指定します。切替先の番号、管理画面の表示名、完全なホスト名はそれぞれ `JCOM_DDNS_NEW_PROVIDER`、`JCOM_DDNS_NEW_PROVIDER_NAME`、`JCOM_DDNS_NEW_TARGET` に指定します。表示名はルーターの一覧で一意に一致する必要があります。値を会話やコマンド引数には入力しないでください。

| 切替先の番号 | ホスト名の扱い | 所有者が切替先用に用意するもの |
|---|---|---|
| 0・1 | 完全な名前をそのまま送信 | `JCOM_DDNS_NEW_USER` に新しい利用者名、macOSキーチェーンに専用パスワード（空白なしの印字可能ASCII 12〜32文字） |
| 2 | 先頭ドメインとの一致を確認し、左端のラベルだけを送信 | macOSキーチェーンに専用トークン（英数字・ハイフン・下線1〜36文字） |
| 3 | 番号2と同じ | 認証欄は空にし、キーチェーンを参照しません |

キーチェーンのサービス名は切替先の番号に合わせて `jcom-router-ddns-0`、`jcom-router-ddns-1`、`jcom-router-ddns-2` のいずれか、アカウント名は `switch` です。旧設定の認証情報は引き継ぎません。管理パスワードや旧パスワード・トークンと同じ値は拒否します。

CLIでの比較は `python3 jcom_router.py preview-setting switch_ddns_provider --router 192.168.1.1`、MCPは `preview_router_setting` に `{"kind":"switch_ddns_provider"}` を渡します。前後の `provider_index` とローカルの登録先を確認してください。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action switch_ddns_provider` が必要です。CLIでは `apply-setting` と `--confirm` で端末から再確認します。MCPでは同じプロセスで30秒以内に `apply_existing_change` へプレビューIDと `confirm: true` を渡します。読み戻しに成功しても外部のDNS更新は未確認です。結果不明時は再送せず管理画面を確認してください。

#### DDNSのユーザー名とパスワードを更新する（実験機能・実機書き込み未検証）

`replace_ddns_credentials` は、ルーターに保存された有効な既存DDNS設定だけを更新します。DDNS事業者側のパスワードやルーター管理用・Wi-Fi用のパスワードは変更しません。認証に失敗するとDNS更新が停止します。登録先へIPアドレスが通知される場合があります。

1. 所有者がローカルで `JCOM_DDNS_PROVIDER` に管理画面のサービス番号（0または1）、`JCOM_DDNS_TARGET` に現在の完全なホスト名（ドットを含む32文字以内）、`JCOM_DDNS_CURRENT_USER` に現在のユーザー名を指定します。ユーザー名を変更する場合だけ `JCOM_DDNS_NEW_USER` も指定します。ユーザー名は英数字と `_.@+-` の1〜32文字に限定します。
2. macOSキーチェーンのサービス名を番号0なら `jcom-router-ddns-0`、番号1なら `jcom-router-ddns-1`、アカウント名を `replacement` として、所有者が新しいDDNS専用パスワードを登録します。実装では空白を含まない印字可能なASCIIの12〜32文字に限定し、既知の伏せ字を拒否します。ユーザー名を変える場合はパスワードも変更してください。認証情報を会話や引数に入力しないでください。
3. CLIの比較は `python3 jcom_router.py preview-setting replace_ddns_credentials --router 192.168.1.1`、MCPは `preview_router_setting` に `{"kind":"replace_ddns_credentials"}` を渡します。変更の有無を `username_changed` と `password_changed` で確認できます。登録先や認証情報は表示されません。
4. 適用には `--enable-experimental-changes` と `--enable-device-action replace_ddns_credentials` が必要です。CLIでは `apply-setting` に `--confirm` を付けて端末で再確認します。MCPでは同じプロセスで30秒以内に `apply_existing_change` にプレビューIDと `confirm: true` を渡します。送信直前に登録内容とキーチェーンを再照合します。読み戻しが伏せ字の場合は結果不明です。自動再送せず管理画面で確認してください。

#### 既存のDDNSトークンを更新する（実験機能・実機書き込み未検証）

管理画面のサービス番号2で、有効なトークン専用設定に限ります。新しいトークンの発行は行いません。所有者がローカルで起動プロセスに次の環境変数を設定します。値は会話、コマンド引数、履歴、共有設定ファイルに残さず、作業後は環境から除いてください。

- `JCOM_DDNS_TARGET` は現在のホスト名と登録先の先頭ドメインをドットでつないだ完全な名前です。末尾のドットは付けません。登録先が一致しない場合は中止します。
- `JCOM_DDNS_NEW_TOKEN` は更新先のトークンです。画面の長さ制限に合わせ、実装では新旧とも英数字・ハイフン・下線の1〜36文字に限定します。現行値が伏せ字の場合は更新できません。

CLIの比較は `python3 jcom_router.py preview-setting replace_ddns_token --router 192.168.1.1`、MCPは `preview_router_setting` に `{"kind":"replace_ddns_token"}` を渡します。値は表示せず、変更の有無を `token_changed` で確認します。外部サービスにIPアドレスが通知される場合があり、認証に失敗するとDNS更新が停止します。

適用時だけ `--enable-experimental-changes` と `--enable-device-action replace_ddns_token` を併用します。CLIは `apply-setting` と `--confirm` で差分を確認して端末で承認します。MCPは同じプロセスで30秒以内に `apply_existing_change` にプレビューIDと `confirm: true` を渡します。送信前に設定と新しいトークンを再照合します。読み戻しでトークンが伏せられた場合も結果は不明です。再送しないでください。

承認記録には設定の比較用ダイジェストを保持します。適用直前に再取得した認証項目を含む設定を、照合後にルーターへ1回だけ送信します。読み戻しで `applied_readback_verified` が返っても、DNSの更新成功は未確認です。`connection_status_after` は読み戻し時点でルーターが報告した状態です。結果が不明なときは再送せず管理画面で確認してください。

### DMZ

現在の転送先が分からない場合は `python3 jcom_router.py screen DMZ --router 192.168.1.1 --current-destination` またはMCPの `read_router_screen` に `{"screen":"DMZ","current_destination":true}` を指定します。`panels.dmz_current.binding` に下表の照合結果を返し、IP・MACアドレス・端末名は表示しません。DMZが無効なら `inactive` と表示し、保存済みの宛先や予約を照合しません。`--target`（MCPでは `lan_ipv4`）とは併用できません。

転送先を照合するにはCLIで `python3 jcom_router.py screen DMZ --router 192.168.1.1 --target 192.168.1.20`、MCPでは `read_router_screen` に `{"screen":"DMZ","lan_ipv4":"192.168.1.20"}` を指定します。アドレスは例です。転送先の照合を指定した場合のみLAN設定、接続端末、DHCP予約を必要に応じて追加照会します。設定変更や外部からの接続試験は行いません。

`panels.dmz_target.matches_active_destination` は有効なDMZの宛先が指定IPと一致する場合のみ真です。端末の同一性は別項目の `binding` で確認します。

| binding | 判定 |
|---|---|
| `connected_and_reserved` | 接続端末と有効な予約のIP・MAC・端末IDが一意に一致 |
| `outside_lan_or_router` | LAN範囲外、ルーター自身、ネットワークまたはブロードキャストアドレス |
| `dhcp_inactive_or_unknown` | DHCPが無効、または有効状態を確認できない |
| `device_unconfirmed` | 接続中の端末を一意に確認できない |
| `reservation_unconfirmed` | 有効な予約との一意な一致を確認できない |
| `unavailable` | 照合に必要な応答を確認できない |

`dmz_target` と `dmz_current` で `binding` が `reservation_unconfirmed` の場合は、同じ照会結果から `reservation_status` に理由を表示します。

| reservation_status | 判定 |
|---|---|
| `table_inactive` | 予約機能が無効 |
| `not_found` | IP・MAC・端末IDのいずれにも一致する予約がない |
| `ambiguous` | IP・MAC・端末IDのいずれかが一致する予約が複数ある |
| `identity_mismatch` | MACまたは端末IDが接続端末と異なる |
| `different_ip` | MACと端末IDは一致するが予約IPが異なる |
| `rule_inactive` | 対象の予約が無効 |

LAN設定、端末一覧、予約一覧にエラーを含む場合は `binding` が `unavailable` になります。予約を自動で追加・修正することはありません。

転送先が一致しても、予約や接続端末が一致するとは限りません。結果には端末名、IP、MACを表示しません。

`set_dmz` は実験対応です。実機書込未検証です。DMZを有効にすると、指定した端末がインターネットから広範な着信を受ける可能性があります。無効化するとDMZ経由の外部接続が停止します。

- 無効化の差分確認は `python3 jcom_router.py preview-setting set_dmz --router 192.168.1.1 --active off` またはMCPの `preview_router_setting` に `{"kind":"set_dmz","active":false}` を指定します。現在の転送先を維持し、端末指定は受け付けません。
- 有効化・転送先変更の差分確認には `--active on --target 192.168.1.20` を使います。MCPでは `active=true` と `lan_ipv4` を指定します。対象はLAN内で接続中の端末に限り、DHCPが有効で既存予約のIPv4・MAC・端末IDが一意に一致する必要があります。予約は作成・変更しません。
- 明示承認後のapplyは再照合し、PUTを1回送信してDMZ設定を読み戻します。有効化時は端末と予約も再照合します。外部からの到達性は検証しません。不一致時は再送せず管理画面で確認してください。

### リモート管理の停止（実験機能・実機書込未検証）

`disable_remote_management` はWAN側の管理接続を無効にします。管理画面には再起動の確認が出ます。通信が切れる場合があるため、LAN側で復旧できることを確認してください。この操作から再起動要求は送りません。

```sh
python3 jcom_router.py preview-setting disable_remote_management --router 192.168.1.1
```

MCPでは `preview_router_setting` に `kind=disable_remote_management` だけを指定します。管理画面のネットワーク詳細形式は `remoteAccess`、リモート管理専用形式は `remoteAccess` と `secureAccess` の両方を停止します。どちらの形式にも一致しない場合は送信しません。ポートと許可元一覧は保持します。

既定はdry-runです。HTTPS、`--enable-experimental-changes`、起動時の `--enable-device-action disable_remote_management` が必要です。CLIは `apply-setting` と `--confirm`、対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。設定と許可元を再確認し、PUTを1回送信して両方を読み戻します。外部からの到達性は検査しません。応答不明や想定外の差分があれば再送せずLAN側で確認してください。

### 有効なリモート管理のポート変更（実験機能・実機書込未検証）

管理画面の `remoteAccess` は `set_remote_management_port`、HTTPS用の `secureAccess` は `set_secure_management_port` で変更します。MCPは `preview_router_setting` に `kind` と `management_port`（1025〜49151の整数）を指定します。現在のポート番号や許可元IPは表示しません。変更先だけを表示します。

```sh
python3 jcom_router.py preview-setting set_secure_management_port --router 192.168.1.1 --management-port 10443
```

選んだ接続方式が既に有効で、全端末許可が無効かつ許可元が1件以上ある場合に限ります。もう一方の管理ポート、常設転送、UPnP、ポートトリガーのTCP着信範囲との競合を拒否します。管理の有効化や許可元の変更は行いません。変更後は従来のポートで接続できなくなる可能性があります。管理画面は再起動の確認を表示するため、LAN側から復旧できる環境で操作してください。再起動要求は送りません。

既定はdry-runです。HTTPSで `--enable-experimental-changes` と `--enable-device-action` に対象操作名を指定します。CLIは `apply-setting`、`--confirm`、対話入力 `APPLY`、MCPは `apply_existing_change` に30秒以内の使い捨てIDと `confirm: true` が必要です。承認後に再照合してPUTを1回だけ送り、設定・許可元・転送関連の一覧を読み戻します。通信失敗や想定外の差分があれば再送しません。外部からの接続可否は確認できません。

### リモート管理の許可元（実験機能・実機書込未検証）

`screen REMOTE_ACCESS` またはMCPの `read_router_screen` に `{"screen":"REMOTE_ACCESS"}` を指定すると、許可元ルールの番号・IPバージョン・範囲指定の有無と登録上限を確認できます。`allow_any=true` は管理画面の「すべての接続を許可」を表します。リモート管理自体の有効状態は `networkOption_get.remote_access` で別に確認します。

`panels.remote_access_allow_list_get.remaining_rules` は残り登録枠です。`overlapping_rule_ids` は同じIPバージョンで許可範囲がほかの行と重なるルール番号を昇順で返します。範囲の端点だけが一致する場合や単一IPが範囲に含まれる場合も対象です。許可元のIP自体は返しません。全端末許可中も保存済みの行を比較します。重なりがあっても片方の削除で許可範囲が変わる場合があります。追加・編集・削除のプレビューで変更前後を確認してください。

接続元のIPが一覧に含まれるかを調べるには、CLIで `python3 jcom_router.py screen REMOTE_ACCESS --router 192.168.1.1 --remote-source 192.0.2.25`、MCPで `read_router_screen` に `{"screen":"REMOTE_ACCESS","remote_source":"192.0.2.25"}` を指定します。アドレスは例です。IPv4またはIPv6を1件指定します。ホスト名やCIDRは指定できません。

`panels.remote_access_allow_list_get.source_check` に、範囲の両端を含めて一致した全ルール番号 `matching_rule_ids` と、許可一覧上の判定 `allowed_by_list` を返します。全端末許可の場合は一致が0件でも真です。リモート管理が無効でも一覧だけを評価します。取得失敗やルール番号の重複時は `unavailable` を確認してください。指定IPは取得した一覧との照合にのみ使い、ルーターへの要求や結果には含めません。CLIの履歴やMCPの入力には残る場合があります。外部から接続できるかは検査しません。

以下はリモート管理が無効な場合に限定しています。管理機能の有効化、ポート変更、全端末の許可は行いません。MCPでは `preview_router_setting` の `kind` として指定します。

| kind | 引数と動作 |
|---|---|
| `add_remote_allow_rule` | `remote_start` に単一IPを指定。範囲なら `remote_end` も指定 |
| `edit_remote_allow_rule` | `rule_id` と追加時と同じ許可元の指定で1件を置換 |
| `delete_remote_allow_rule` | `rule_id` で1件を削除 |
| `restrict_remote_access` | 追加引数なし。「すべての接続を許可」を解除して登録済みのルールに制限。空の一覧は拒否 |

追加・編集・削除は全端末許可が解除されているときだけ可能です。追加・編集では同じIPバージョンのグローバルIPv4またはIPv6を最大256アドレスまで指定でき、既存範囲との重複は拒否します。

```sh
python3 jcom_router.py screen REMOTE_ACCESS --router 192.168.1.1
python3 jcom_router.py preview-setting add_remote_allow_rule --router 192.168.1.1 --remote-start "$APPROVED_SOURCE"
python3 jcom_router.py preview-setting edit_remote_allow_rule --router 192.168.1.1 --rule-id 4 --remote-start "$FIRST_IP" --remote-end "$LAST_IP"
python3 jcom_router.py preview-setting delete_remote_allow_rule --router 192.168.1.1 --rule-id 4
python3 jcom_router.py preview-setting restrict_remote_access --router 192.168.1.1
```

出力では許可元のIPを伏せます。入力はCLIの引数やMCPの履歴に残る場合があります。将来接続できる端末が変わるため、管理画面と入力値を照合してから個別に承認してください。既定はdry-runです。実験的な変更の承認後は、許可一覧とネットワーク詳細の再照合、1回の送信、読み戻しを行います。結果不明時は再送しません。外部からの接続試験は行いません。

### ネットワーク詳細・VPNパススルー

`set_wan_ping_blocking` と `set_icmpv6_blocking` の `active=true` はそれぞれWAN側のPing遮断とICMPv6遮断を有効にします。監視やIPv6通信に影響する可能性があります。`set_multicast` はマルチキャストの有効・無効を切り替えます。CLIでは例として `python3 jcom_router.py preview-setting set_multicast --router 192.168.1.1 --active on` で差分を確認できます。

`NETWORK` 画面でIPsec、PPTP、L2TPの通過設定を確認できます。例えば `python3 jcom_router.py preview-setting set_vpn_passthrough --router 192.168.1.1 --vpn ipsec --active on` はIPsecだけの変更案を表示します。変更によってVPN接続が切れる可能性があります。

`networkOption_get` は取得できた正の整数のNATタイマーを `nat_tcp_timer` と `nat_udp_timer` に元の値で表示します。管理画面のヘルプによると、保持時間はIPv4とIPv6に共通です。実機での受理と工場出荷値は未確認です。

- 秒数指定はTCPが `set_nat_tcp_timer`（30〜432000秒）、UDPが `set_nat_udp_timer`（30〜3600秒）です。CLI例は `python3 jcom_router.py preview-setting set_nat_udp_timer --router 192.168.1.1 --timer-seconds 600`、MCPの `preview_router_setting` では `{"kind":"set_nat_udp_timer","timer_seconds":600}` です。固定値操作の許可は流用できません。

- 管理画面の補完値1500秒に固定する場合、TCPは `set_nat_tcp_timer_1500`、UDPは `set_nat_udp_timer_1500` を選びます。MCPの `preview_router_setting` では `kind` だけを渡します。CLIの比較例は `python3 jcom_router.py preview-setting set_nat_tcp_timer_1500 --router 192.168.1.1` です。
- 両タイマーを含む全項目を取得できた場合のみ、選んだ側を変更します。NATの接続維持に影響する可能性があります。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action` に対象の操作名、30秒以内の個別承認が必要です。応答が不明な場合は読み戻しが一致しても再送しません。

管理画面はネットワーク詳細を一括送信します。変更対象以外の項目を維持できない場合や承認後に値が変わった場合は送信しません。送信後は全項目を照合します。実機書き込みは未検証です。VPNサーバーやクライアントの設定変更は未対応です。

### ALG（アプリケーションレベルゲートウェイ）

`alg_get` でサービスごとの有効状態を確認できます。`set_alg` は指定した1件の状態だけを変更します。SIP電話やIPsec VPNなどの通信に影響する可能性があります。管理画面と同じく一覧全体を送信するため、未知のサービスや項目、IDやサービスの重複、プレビュー後の一覧変化があれば送信しません。明示承認後のPUTは1回だけで、読み戻した全行を順番も含めて照合します。実機書き込みは未検証です。

### ポートトリガー

`read_router_screen` の `PORT_TRIGGERING` でルールID、有効状態、きっかけになる送信ポート（trigger）と着信を許可するポート（forward）を確認できます。説明欄は表示しません。該当する通信があると着信を許可する可能性があるため、範囲を必要最小限にしてください。

CLI では `python3 jcom_router.py screen PORT_TRIGGERING --router 192.168.1.1 --port 3050 --protocol TCP`、MCP では `read_router_screen` に `{"screen":"PORT_TRIGGERING","port":3050,"protocol":"TCP"}` を指定すると、登録ルールを絞り込めます。ポート番号は1〜65535、プロトコルは TCP または UDP です。対象ポートへの通信は行いません。

`panels.rule_matches.active` は全体の有効状態（不明なら null）です。`matches` は無効な登録も含み、各行の `matched_ranges` に送信側の `trigger`、着信側の `forward`、またはその両方を示します。一致がなければ空配列、一覧を確認できない場合は `unavailable` に `porttriggering_list` を返します。現在の開放状態は判定できません。

`preview_router_setting` の `kind` に次の操作を指定します。編集と有効切替は同じ更新APIを使います。

| kind | kind以外の必須引数 |
|---|---|
| `add_port_trigger` | `rule_name`（半角英数字、下線、ハイフンの1〜16文字）と下記の6項目。新規ルールは有効 |
| `edit_port_trigger` | `rule_id` と下記の6項目のうち変更する1項目以上。説明と有効状態は維持 |
| `rename_port_trigger` | `rule_id` と `rule_name`（追加時と同じ制限）。説明だけを変更し、有効状態と両方のポート範囲・プロトコルを維持 |
| `set_port_trigger` | `rule_id` と `active`（真偽値） |
| `delete_port_trigger` | `rule_id` |

送信側は `trigger_start`、`trigger_end`、`trigger_protocol`、着信側は `forward_start`、`forward_end`、`forward_protocol` を指定します。各ポートは1〜65535、単一ポートは開始と終了を同じ値にします。プロトコルはそれぞれ TCP、UDP、TCP/UDP から選択します。

```sh
python3 jcom_router.py screen PORT_TRIGGERING --router 192.168.1.1
python3 jcom_router.py preview-setting add_port_trigger --router 192.168.1.1 --rule-name example --trigger-start 53000 --trigger-end 53000 --trigger-protocol TCP --forward-start 54000 --forward-end 54001 --forward-protocol UDP
python3 jcom_router.py preview-setting edit_port_trigger --router 192.168.1.1 --rule-id 3 --forward-end 54002
python3 jcom_router.py preview-setting rename_port_trigger --router 192.168.1.1 --rule-id 3 --rule-name example
python3 jcom_router.py preview-setting set_port_trigger --router 192.168.1.1 --rule-id 3 --active off
```

例えばMCPで `preview_router_setting` に `{"kind":"edit_port_trigger","rule_id":3,"forward_end":54002}` を渡すと、着信側の終了番号だけを変更する案を表示します。`changed_fields` と `after_proposed` で公開範囲を確認してください。省略項目は読み取った値を維持し、範囲の逆転や競合がある場合は送信しません。

名前変更では新旧の説明を表示せず、指定名との一致を `name_matches` で示します。他の行と大文字・小文字だけが異なる名前も拒否します。

追加・範囲編集・有効化の前に、送信側同士、着信側同士の範囲とプロトコルを比較します。着信側は常設転送・UPnPとも比較します。これらの一覧が承認時に変わっていれば送信を中止します。送信後の読み戻しで一覧が変わった場合は、競合のない変化でも結果不明とし、再送しません。常設転送の追加・内部ポート編集・範囲変更・転送先変更でもトリガーの着信範囲を照合します。無効な行でも範囲を予約済みとして扱います。トリガー全体の有効切替は送信内容を確認できていないため未対応です。

### 保護者向け制限の確認と変更

`read_router_screen` で次の画面を選び、`entries` のルールID、適用時間、有効状態を確認します。サイト名・キーワード・端末名・MACアドレスは表示しません。管理画面で対象を特定できない場合は送信しないでください。`format_unavailable` は既知の形式と一致しないため個別ルールを取得できなかったことを示します。

| 画面 | 時間帯の変更 | 1件の削除 | 特定端末の除外設定 |
|---|---|---|---|
| `MANAGED_SITES` | `schedule_managed_site` | `delete_managed_site` | `trust_managed_site` |
| `MANAGED_SERVICES` | `schedule_managed_service` | `delete_managed_service` | `trust_managed_service` |
| `MANAGED_DEVICES` | `schedule_managed_device` | `delete_managed_device` | 対象外 |

CLIの `get managed_sites_get`・`get managed_services_get` またはMCPの `read_router_screen`（`MANAGED_SITES`・`MANAGED_SERVICES`、対象指定なし）では、`trust_summary` に除外登録の総数（`total`）、有効件数（`enabled`）、無効件数（`disabled`）を表示します。制限全体が無効でも登録内容を集計します。除外一覧が取得できない場合や識別情報が重複する場合は `null` です。端末名・端末ID・MACは表示しません。

既存の除外を切り替えた後は、一覧の差分に加えて、指定IPに接続している端末のIDとMACを再照合します。照合できない場合は結果不明とし、再送しません。除外登録の新規追加・削除は未対応です。

編集や削除の前に、登録名またはポートからルール番号を照合できます。CLIでは `python3 jcom_router.py screen 画面名 --router 192.168.1.1` に下表の引数を加えます。MCPでは `read_router_screen` に右列の例を渡します。

| 画面名 | CLIの追加引数 | MCPの引数 |
|---|---|---|
| `MANAGED_SITES` | `--site-type site --rule-name https://example.invalid` | `{"screen":"MANAGED_SITES","site_type":"site","rule_name":"https://example.invalid"}` |
| `MANAGED_SITES` | `--site-type keyword --rule-name example` | `{"screen":"MANAGED_SITES","site_type":"keyword","rule_name":"example"}` |
| `MANAGED_SERVICES` | `--rule-name example` | `{"screen":"MANAGED_SERVICES","rule_name":"example"}` |
| `MANAGED_SERVICES` | `--protocol TCP --port 443` | `{"screen":"MANAGED_SERVICES","protocol":"TCP","port":443}` |

登録名は大文字・小文字を区別せず、サイトは末尾のスラッシュ1個を無視して全体を比較します。ポートは範囲の両端を含み、TCP/UDP共通ルールはどちらにも一致します。`panels.rule_matches.entries` には無効な登録も含めて一致した全件の番号・予定・有効状態を返します。複数一致した場合は対象を確認してから変更してください。`unavailable` に `rule_matches` があれば照合できていません。通信可否は判定しません。

照合は取得した一覧を使い、指定サイトには接続しません。検索語はルーターへの要求や結果に含めませんが、CLIの履歴やMCPの入力に残る場合があります。端末指定とは併用できません。

接続中の端末だけを調べるには、CLIで `python3 jcom_router.py screen MANAGED_DEVICES --router 192.168.1.1 --target 192.168.1.20`、MCPで `read_router_screen` に `{"screen":"MANAGED_DEVICES","lan_ipv4":"192.168.1.20"}` を指定します。IPは例です。通常の一覧の代わりに `panels.target_summary` を返します。端末名、IP、MAC、ほかの端末の設定は表示しません。実機照合は未検証です。

- `MANAGED_DEVICES` は全体モード（`default_type`）と対象端末の例外（`exceptions`）を表示します。例外にはルール番号、許可・拒否、有効状態と予定が含まれます。
- `MANAGED_SITES` と `MANAGED_SERVICES` は各分類の除外登録を照合します。`trust_active` が `true` なら除外有効、`false` なら除外無効、`matching_rows` が0で `null` なら登録なしです。
- `feature_active` は分類全体の有効状態です。無効でも保存された例外を表示します。未接続、重複、識別情報の矛盾や取得失敗は `unavailable` を確認してください。現在の通信可否や予定の適用中かどうかは判定しません。

`preview_router_setting` に上表の `kind` と以下の引数を渡します。

- 時間帯の変更には `rule_id` と、曜日配列 `days`（mon〜sun）、`start_time`、`end_time` のうち変更する項目を指定します。例えば `{"kind":"schedule_managed_site","rule_id":3,"end_time":"21:00"}` は曜日と開始時刻を維持します。常時適用から切り替える場合は3項目すべてが必要です。同日内の毎正時で、終了は24:00までです。常時適用に戻す場合は曜日と時刻を省き、`rule_id` と `always: true`（CLIは `--always`）を指定します。許可・拒否の種別は維持します。
- 削除には `rule_id` だけを追加します。許可ルールの削除で端末が接続できなくなる場合があります。端末制限のモード変更や一括削除は行いません。
- 除外設定には `lan_ipv4` と `active` を指定します。**true は対象端末をその分類の制限から除外し、false は除外を解除します。** 接続端末と既存の除外一覧を照合し、承認後に端末IDやMACアドレスが変わっていたら停止します。管理画面と同じく一覧全体を送るため、他の画面との同時編集は避けてください。

以下は確認だけを行う例です。

```sh
python3 jcom_router.py screen MANAGED_SITES --router 192.168.1.1
python3 jcom_router.py preview-setting schedule_managed_site --router 192.168.1.1 --rule-id 3 --days mon wed --start-time 18:00 --end-time 21:00
python3 jcom_router.py preview-setting delete_managed_service --router 192.168.1.1 --rule-id 4
python3 jcom_router.py preview-setting trust_managed_site --router 192.168.1.1 --target 192.168.1.20 --active off
```

### 保護者向け制限の対象変更

既存の1件を `rule_id` で指定します。時間帯と有効状態を維持し、変更項目を `changed_fields` に表示します。ルール名、URL、端末名、MACアドレスは結果に表示しないため、管理画面で対象を照合してください。

| `preview_router_setting` の kind | `rule_id` に加える引数 |
|---|---|
| `edit_managed_site` | `site_type`（site または keyword）と `rule_name`。新規登録と同じ入力条件です |
| `edit_managed_service` | `rule_name`、`protocol`、`start_port`、`end_port` のうち変更する項目だけ指定します。例として `{"kind":"edit_managed_service","rule_id":5,"end_port":120}` は終了ポートだけを変更します。他のルールとのポート範囲の重複を同じプロトコルで拒否します |
| `edit_managed_device` | 接続中の変更先の `lan_ipv4` と既存の例外の `effect`（allow または block）。サービス一覧は維持します |

変更後は元の対象から制限や許可が外れます。端末の通信が切れる場合があります。既定は比較のみで、実機書き込みは未検証です。

```sh
python3 jcom_router.py preview-setting edit_managed_site --router 192.168.1.1 --rule-id 3 --site-type site --rule-name https://example.invalid
python3 jcom_router.py preview-setting schedule_managed_service --router 192.168.1.1 --rule-id 4 --always
```

### 保護者向け制限の全体切り替え

`preview_router_setting` で分類ごとに比較します。**制限の解除や管理端末の通信遮断につながる操作です。実機書き込みは未検証です。**

| kind | 引数と動作 |
|---|---|
| `set_managed_sites_active` | `active` でサイト制限を一括で有効・無効にします |
| `set_managed_services_active` | `active` でサービス制限を一括で有効・無効にします |
| `set_managed_devices_active` | `active` と現在の既定動作 `effect`（allow または block）を指定。既定動作が一致しない場合は中止します |
| `change_managed_device_mode` | `effect` に変更後の既定動作を指定。端末制限が無効で例外が0件のときだけ変更し、無効のまま維持します |
| `allow_all_managed_devices` | 引数なし。有効中で例外0件の端末制限を既定許可に変更。全端末に対する既定の拒否が解除されます |
| `block_all_managed_devices` | 引数なし。有効中で例外0件の端末制限を既定拒否に変更。**操作端末を含む全端末が通信できなくなる可能性があります** |

CLIの `get managed_devices_get` とMCPの `read_router_screen`（`MANAGED_DEVICES`、端末指定なし）では、`mode_change_impact` で逆の既定動作に切り替える影響を確認できます。`affected_rule_ids` は無効な例外も含めて許可・拒否別に表示します。`enabled_exception_count` は有効な件数、`scheduled_exception_count` は時間指定の件数で、現在の通信可否は示しません。例外が残る場合は `blocked_by: existing_exceptions` となり、削除や切替は実行しません。例外がなく形式を確認できた場合の `preview_change` は比較用の引数です。機器の照合や承認は別途必要です。

端末制限が有効なまま既定動作を変える場合は、現地で復旧できることを確認してください。CLIの比較例は `python3 jcom_router.py preview-setting allow_all_managed_devices --router 192.168.1.1`、MCPの `preview_router_setting` には `kind` だけを渡します。既定は比較のみです。適用にはHTTPS、`--enable-experimental-changes`、`--enable-device-action` に切替先の操作名、30秒以内の明示承認が必要です。実機書き込みは未検証です。

有効・無効の切り替えでは既存ルールと除外端末を含む一覧を送ります。管理画面では端末モード変更時に例外リストが消え、追加の削除要求が発生し得るため、このツールは例外が残っている場合に送信しません。承認後に一覧を再照合し、PUTは1回だけ行います。次は比較のみの例です。

```sh
python3 jcom_router.py preview-setting set_managed_sites_active --router 192.168.1.1 --active on
python3 jcom_router.py preview-setting set_managed_devices_active --router 192.168.1.1 --effect allow --active on
python3 jcom_router.py preview-setting change_managed_device_mode --router 192.168.1.1 --effect allow
```

### 保護者向け制限の新規登録

`preview_router_setting` で1件の追加案を作ります。次の引数に加え、時間帯を `days`、`start_time`、`end_time` で指定します。常時適用する場合は時間帯を省き、明示的に `always: true` を指定してください。

| kind | 対象の指定 |
|---|---|
| `add_managed_site` | `site_type` は `site` または `keyword`。`rule_name` は http/https のホストだけのURL、またはキーワード |
| `add_managed_service` | `rule_name` は半角英数字、下線、ハイフンで1〜32文字。`protocol` は TCP、UDP、TCP/UDP。`start_port` と `end_port` は1〜65535 |
| `add_managed_device` | 接続中の端末の `lan_ipv4` と `effect`（`allow` は許可、`block` は拒否）。全体が許可なら拒否、全体が拒否なら許可の例外だけを追加 |

ルール名は結果に含めませんが、入力はMCPクライアントやシェル履歴に残る場合があります。秘密の値は指定しないでください。制限全体が無効、空きが不明、同じ対象が登録済み、サービスのプロトコルとポートが重複する場合は停止します。既存の全体モードは変更しません。操作中の端末を拒否すると接続が切れるおそれがあります。

以下は送信しない例です。

```sh
python3 jcom_router.py preview-setting add_managed_site --router 192.168.1.1 --site-type site --rule-name https://example.invalid --always
python3 jcom_router.py preview-setting add_managed_service --router 192.168.1.1 --rule-name example --protocol UDP --start-port 55000 --end-port 55001 --days mon fri --start-time 18:00 --end-time 21:00
python3 jcom_router.py preview-setting add_managed_device --router 192.168.1.1 --target 192.168.1.20 --effect block --days mon --start-time 20:00 --end-time 22:00
```

### Wake-on-LAN・MACフィルター・MACパススルー

`read_router_screen` で `WOL`、`MAC_FILTERING`、`MAC_PASSTHROUGH` のいずれかを選び、`entries` で登録済みのルールIDを確認します。端末名とMACアドレスは非表示です。所有者が対象を特定できない場合は送信しないでください。

特定の端末だけを調べる場合は、CLIで `python3 jcom_router.py screen WOL --router 192.168.1.1 --target 192.168.1.20`、MCPで `read_router_screen` に `{"screen":"WOL","lan_ipv4":"192.168.1.20"}` を指定します。IPは例です。画面名を `MAC_FILTERING` または `MAC_PASSTHROUGH` に替えて同様に照合できます。実機照合は未検証です。

- `panels.target_summary` に接続状態（`connected`）、該当件数（`matching_rows`）、対象のルール（`entries`）を返します。端末名、IP、MAC、ほかの端末のルールは返しません。照会だけで起動や設定変更は行いません。
- MACフィルターとMACパススルーでは、接続中の端末に限り、ルールごとの `active` と全体の `feature_active` を分けて表示します。全体の状態が不明な場合は `null` です。MACフィルターの `filter_mode` は許可リスト（`whitelist`）または拒否リスト（`blacklist`）です。
- WOLで切断中の場合は、端末一覧の最終IPと有効なIP予約を照合し、端末IDとMACが一意に一致する場合に限り表示します。照合不能や取得失敗は `unavailable` に表示します。登録が見つかっても起動できるかどうかは分かりません。

| `preview_router_setting` の kind | 必須引数 | 内容 |
|---|---|---|
| `add_wol` | lan_ipv4 | 接続中の端末を起動対象として登録 |
| `delete_wol` | rule_id | 起動対象から1件削除 |
| `wake_device` | rule_id | 登録済みで切断中と確認できた端末に起動を要求 |
| `add_mac_filter` | lan_ipv4, filter_mode | 接続中の端末を有効なルールとして追加 |
| `set_mac_filter` | rule_id, filter_mode, active | 1件の有効・無効を変更 |
| `delete_mac_filter` | rule_id, filter_mode | 1件削除 |
| `change_mac_filter_mode` | filter_mode, new_filter_mode, clear_rule_count | 登録ルールを全件消去して許可・拒否モードを変更 |
| `set_mac_passthrough_active` | active | 個別ルールを維持し、パススルー全体を有効化・無効化 |
| `add_mac_passthrough` | lan_ipv4 | 接続中の端末をパススルー対象に登録 |
| `replace_mac_passthrough` | rule_id, lan_ipv4 | 有効状態を保ったまま対象端末を差し替え |
| `delete_mac_passthrough` | rule_id | 1件削除 |

`filter_mode` は現在の `blacklist`（拒否）または `whitelist`（許可）と一致する必要があります。操作中の端末が接続できなくなる危険があります。

**`change_mac_filter_mode` を適用すると、無効な行を含む既存ルールが全件消去されます。** `new_filter_mode` に切替先、`clear_rule_count` に消去を承認する件数を指定します。比較時に `cleared_rule_ids` を確認してください。指定件数が違う場合や承認後にルールが変わった場合は送信しません。管理画面の説明では許可リストは1件以上登録するまで機能しません。消去後の自動復元はありません。

`set_mac_passthrough_active` は登録一覧を含む全体設定を送信します。端末の通信経路や外部への公開範囲が変わる可能性があります。いずれも既定は比較のみで、実機書き込みは未検証です。

以下は登録内容と変更案の確認だけを行います。

```sh
python3 jcom_router.py screen WOL --router 192.168.1.1
python3 jcom_router.py preview-setting wake_device --router 192.168.1.1 --rule-id 3
python3 jcom_router.py preview-setting set_mac_filter --router 192.168.1.1 --rule-id 4 --filter-mode blacklist --active off
python3 jcom_router.py preview-setting change_mac_filter_mode --router 192.168.1.1 --filter-mode blacklist --new-filter-mode whitelist --clear-rule-count 2
python3 jcom_router.py preview-setting set_mac_passthrough_active --router 192.168.1.1 --active off
python3 jcom_router.py preview-setting add_mac_passthrough --router 192.168.1.1 --target 192.168.1.20
```

起動要求の場合、`wake_response_received` はルーターが応答したことだけを示します。`connected_after_request` は送信直後に1回照会した接続状態で、不明なら `null` です。起動成功を示すものではありません。応答断の場合も自動再送しません。

### 実験的な設定変更・端末起動要求・疎通診断・無線チャネル測定（実機書込未検証）

既定はdry-runです。所有者の検証環境でのみ使用してください。常設転送の変更でサービスの公開範囲が変わり、削除すると通信が途切れる場合があります。予約の変更は次回のIP取得に影響します。UPnPを有効にするとLAN端末が自動でポート転送を要求できます。再起動予定を有効にすると、指定した曜日・時刻に通信が切断される可能性があります。本体の即時再起動・初期化には別途、操作ごとの起動オプションが必要です。

- MCPでは起動時に `--enable-experimental-changes` を指定し、上表のプレビューを呼びます。`preview_only` の場合に限り、同じプロセス内で最長5分間有効な `preview_id` が発行されます。新しいプレビューで前のIDは無効になります。
- 変更前後と影響を所有者が確認し、その1件を承認したら `apply_existing_change` に `preview_id` と真偽値の `confirm: true` だけを渡します。IDは1回限りで、設定値や任意のURLを追加指定できません。IP予約・常設転送の新規追加や期限付き転送の許可とは独立しています。
- CLIでは上の例の `preview-rule` を `apply-rule`、`preview-setting` を `apply-setting` に置き換えます。`--enable-experimental-changes` と `--confirm` を両方付け、表示された差分を確認して端末で `APPLY` と入力した場合だけ送信します。`preview-*` は常に読み取り専用です。
- 承認後に再ログインして対象を照合します。元の設定や送信内容が変化した場合は停止します。照合と送信は別の通信なので並行編集は避けてください。設定変更の送信は1回で、応答が途切れても対象の設定を1回読み戻します。送信応答が途切れた場合やエラーを示す場合は、読み戻しが一致しても適用成功とは判定しません。疎通診断とPing停止は要求への応答だけを確認します。自動再送や取り消しは行いません。
- `applied_readback_verified` は対象設定が期待値と一致した状態です。ほかの画面への影響や通信の成立は確認できません。`write_outcome_uncertain` または通信断の場合は再実行せず管理画面を確認してください。実機の応答形式が想定と違う場合も結果不明になります。

## 常設設定のリクエスト下書き（検証中・送信不可）

`prepare` / `prepare_router_change` は `preview` に加え、ファームウェア2.1.5の管理画面で使われる書込形式、実LANサブネット、端末識別情報、同一IP・別IP予約の衝突、既存転送、登録上限を照合します。認識できない一覧形式やファームウェアは停止します。管理画面のリクエスト形式は確認済みですが、書込の実機成功は未検証です。**本機能は読み取りだけを実行し、設定変更を送信できません。**

```sh
python3 jcom_router.py prepare add_static_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --internal-port 55000 --protocol UDP
python3 jcom_router.py prepare add_static_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --internal-port 55000 --external-port-end 55010 --protocol UDP
python3 jcom_router.py prepare reserve_ip --router 192.168.1.1 --target 192.168.1.20
python3 jcom_router.py prepare reserve_ip --router 192.168.1.1 --target 192.168.1.20 --reserved-ipv4 192.168.1.42
```

- `request_draft_only`: 衝突等がない場合のリクエスト形式を表示。MAC、端末識別子、端末名は返しません。
- `already_configured`: すでに同じ設定があり、リクエスト下書きは作成しません。
- `review`: 照合できない設定・重複・上限などを検出し、リクエスト下書きは作成しません。

## 実験的な新規追加（HGJ310V4 2.1.5限定）

**実機書込未検証。** 管理画面のPOST形式と読み取り応答を確認し、送信と読み戻しはモックで検証しました。実機での保存、再起動の有無、外部からの到達性は未確認です。初回のIP予約で再起動する可能性があります。常設転送は対象サービスをインターネットに公開し得ます。所有者が対象と影響を確認して承認した検証環境でのみ使用してください。

### CLI

次の例は両方とも **dry-run** です。認証して現状を読みますが、設定は保存しません。アドレスとポートは例です。

```sh
python3 jcom_router.py apply reserve_ip --router 192.168.1.1 --target 192.168.1.20
python3 jcom_router.py apply add_static_forward --router 192.168.1.1 --target 192.168.1.20 --external-port 55000 --internal-port 55000 --protocol UDP --rule-label example
```

承認した1件のコマンドに **`--enable-experimental-creation` と `--confirm` の両方** を付けると実際に送信できます。片方だけなら下書きです。IP予約では接続中の端末を現在のIPv4で特定し、予約先を省略するとそのIPを予約します。常設転送には同じ端末のIP予約と、英数字・ハイフン・下線1〜32文字のルール名が必要です。予約と転送を連続で自動実行しません。

### MCP

通常の実機MCPでは追加ツールは非公開です。起動引数に `--enable-experimental-creation` を加えた場合だけ `apply_router_creation` が使えます。下書きには常に `prepare_router_change` を使います。追加ツールは呼び出しごとにJSONの真偽値 `confirm: true` が必須で、省略・文字列・数値は拒否します。期限付きUPnPの許可は別です。

| kind | confirm 以外の必須引数 |
|---|---|
| `reserve_ip` | `kind`, `lan_ipv4` |
| `add_static_forward` | `kind`, `lan_ipv4`, `external_port`, `internal_port`, `protocol`（TCP、UDP、TCP/UDP）, `rule_label` |
| `add_static_forward`（定義済み） | `kind`, `lan_ipv4`, `service_preset` |

現在のIPをそのまま予約する場合も、`reserved_ipv4` の省略にかかわらず、プレビューから有効なDHCP配布範囲と管理画面で指定可能なアドレスかを確認します。端末一覧に同じIP・端末ID・MACの重複がある場合は、切断中の記録も含めて送信を中止します。読み戻した新規予約にエラーや無効状態があれば結果不明とし、再送しません。

IP予約と常設転送の新規行では、送信項目のほかにルーターが割り当てた `id` を許容します。IP予約では `active` があれば `true` の場合のみ許容します。それ以外の未知の項目があれば `write_outcome_uncertain` とし、再送せず管理画面での確認を求めます。

現在のIPまたは別のIPを予約するときはDMZ・常設転送・UPnPの取得結果を、常設転送を追加するときは既存の常設転送・UPnPと外部ポート範囲を確認します。対象外に見える行でもエラー情報があれば競合を除外できないため、`review` で送信を止めます。管理画面で一覧の取得状況を確認してください。

新規の `reserve_ip` で現在と別のアドレスを予約する場合は、端末の現在のIPを `lan_ipv4`（CLIの `--target`）、希望するIPを `reserved_ipv4`（`--reserved-ipv4`）に指定します。プレビュー・下書き・承認後の追加で同じ値を使います。予約先は有効なDHCP配布範囲内で、ルーターと上位3オクテットが一致し、末尾が1〜254の未使用アドレスに限ります。端末・予約一覧、現在のIPと予約先に関係する常設転送・UPnP・有効なDMZを確認します。一覧にない固定IPとの重複は検出できません。

POST応答と予約一覧の照合に成功した場合、LANのIPv4設定と接続端末を再取得します。現在のIPをそのまま予約した場合も、DMZ・常設転送・UPnP一覧を送信前と比較します。ほかの端末によるUPnP一覧の変化でも結果不明になる場合があります。

| `reservation_client_state` | 読み戻した時点の判定 |
|---|---|
| `at_reserved_ip` | 対象端末が予約したIPで接続中。現在のIPをそのまま予約した場合も含む |
| `at_previous_ip` | 予約は登録済み。端末はまだ元のIPで接続中 |
| `unconfirmed` | 接続端末の重複・切断、関連設定の変化、取得失敗などで確認できない。`settings_match: true` でも結果不明として再送しない |

POST応答や予約一覧の確認に失敗した場合は端末の再照合を行わず、この項目は返しません。次回のDHCP更新で通信が切れる場合があります。実機書き込みは未検証です。既存予約のIP変更は `edit_reservation` を使います。別端末への付け替えは管理画面で変更先の端末IDが送信されるか確認できないため未対応です。

範囲を追加する場合は、プレビュー・下書き・承認後の追加で同じ `external_port_end`（CLIは `--external-port-end`）を指定します。`external_port` と `internal_port` を同じ開始番号にし、終了番号は内外共通です。たとえば55000〜55010は両端を含む11ポートです。省略時は従来どおり単一ポートです。常設転送・UPnP・トリガーの着信範囲と重なる場合は同じプロトコルでの追加を拒否します。範囲全体が公開対象になるため、必要なポートを確認してください。

### 常設転送のプロトコルと定義済みサービス

`TCP/UDP` は両方の通信を1件の常設ルールで扱います。片方だけでも既存の転送と競合すれば追加できません。期限付きUPnPには使えません。

常設転送の一覧と対象IPの照会では、名前・プロトコル・外部と内部の両ポート範囲が定義と一致した行だけに `service_preset` を表示します。`preset_forward` の変更前にも現在の定義名を表示します。例えばFTPからHTTPSに変更する場合、変更前は `FTP`、変更案は `HTTPS` です。名前だけが一致する場合は変更前が `null` になります。定義との一致は実際のサービスの稼働を示しません。

管理画面と同じサービスを選ぶには、手入力のポート・プロトコル・ルール名を省き、`service_preset` を指定します。追加時は以下の下書きで転送先と公開範囲を確認し、実際の送信には通常の新規追加と同じ個別承認が必要です。実機書き込みは未検証です。

```sh
python3 jcom_router.py prepare add_static_forward --router 192.168.1.1 --target 192.168.1.20 --service-preset HTTPS
```

| プロトコル | サービス名と内外共通ポート |
|---|---|
| TCP | HTTP 80、HTTPS 443、FTP 20〜21、SMTP 25、POP3 110、NNTP 119、Telnet 23、IRC 194、Finger 79、Gopher 70、LDAP 389、UUCP 540、RDP 3389 |
| UDP | TFTP 69、SNMP 161〜162 |

定義は管理画面の選択肢です。公開の安全性やサービスの動作は保証されません。特に管理用サービスをインターネットへ直接公開しないでください。

### 送信結果の見方

常設転送の編集・再開では、プレビューから承認までにIP予約一覧が変わると送信を中止します。送信応答と転送一覧が正常な場合も、予約一覧と変更後の転送先端末を再照合します。予約一覧の順序変更や端末の切断、取得失敗は結果不明として再送しません。停止・削除には転送先の接続や予約を求めません。

IP予約と常設転送の追加にはDHCPが有効であることが必要です。常設転送の追加・編集・再開では転送先の予約が無効なら送信しません。毎回、最新の設定を取得して再照合します。照合と追加は別の通信なので、同時に他の画面から変更しないでください。設定のPOSTは1回までです。応答が失われても対象の一覧をGETで1回読み戻し、自動再送・取り消しは行いません。

- `already_configured` / `review` なら設定は送信していません。既存ルールを上書きしません。
- `settings_match: true` は対象一覧に一致する1件が増え、既存行と一覧の付随設定が維持されたことを示します。外部からの接続は確認しません。
- 常設転送の追加・編集・再開では、転送先を確認できた後にLAN設定、UPnP転送一覧、ポートトリガー一覧も各1回読み戻します。追加時の `forwarding_context_match` は全件一致で true、差分ありで false、未照合・取得失敗で null です。一覧の順序や無関係なUPnP登録の変化でも結果不明とし、再送しません。既存ルールの編集・再開では承認時にもプレビュー時の3項目と照合し、差分があれば送信しません。
- 常設転送の追加でPOST応答と転送一覧が正常な場合、IP予約一覧と端末一覧を各1回読み直します。`destination_verified: true` は予約一覧が送信前と同じで、転送先のIP・端末ID・MACが接続中の端末と一意に一致したことを示します。予約一覧の順序だけが変わった場合も結果不明とします。`false` は照合不成立、`null` は未照合または取得失敗です。どちらも成功扱いせず再送しません。
- `post_response_received: true` はPOSTの応答をJSONオブジェクトとして受け取れたことを示し、エラー応答も含みます。`applied_readback_verified` は応答にエラーがなく、読み戻しも一致した場合に限ります。応答が途切れた場合やエラーが返った場合は、一覧が一致しても結果不明です。
- `write_outcome_uncertain` は読み戻し失敗、重複、想定外の差分などで結果が不明です。`changes_applied` は `null` です。**再送せず、管理画面で確認してください。** CLIで実送信を指定した場合、結果不明と `review` は終了コード1です。
- `write_verified_on_device: false` は、この実装の実機書込試験が未完であることを示します。個々の呼び出しの結果は `status` で確認してください。

## 接続端末とポートをまとめて確認

CLIでも次の読み取り専用コマンドを使えます。ルーターのアドレスは例です。

| CLI | MCP | 確認内容 |
|---|---|---|
| `python3 jcom_router.py settings --router 192.168.1.1` | `get_router_settings` | IP予約と常設転送の有効状態・件数・上限 |
| `python3 jcom_router.py capabilities --router 192.168.1.1` | `get_router_capabilities` | 各機能の応答有無・有効状態・既知の一覧の件数 |
| `python3 jcom_router.py audit --router 192.168.1.1` | `audit_router_inventory` | 端末ごとの予約と転送の照合 |

`audit` の表示上限は `--max-devices`（MCPは `max_devices`）で1〜100台、既定は40台です。集計には表示上限を超えた端末も含みます。CLIでLAN内IPv4と端末名を表示する場合だけ `--include-local-details` を付けてください。

UPnP全体の `upnp_enabled` が無効なら、個別の転送が有効と記録されていても有効件数に含めません。全体の状態または転送一覧を取得できない場合は `totals.enabled_upnp_rules` が `null` になり、`unavailable_tables` にそれぞれ `upnp_get` または `upnp` が入ります。

実機接続を設定したMCPで「IP予約された端末と、その端末へのポート転送を一覧にして」と依頼すると、`audit_router_inventory` が接続状況・IP予約・常設／UPnP転送を照合します。ルールは外部／内部ポート、プロトコル、有効状態を確認できます。**これはルーター設定の確認であり、インターネットからの到達性テストではありません。**

既定は匿名の端末ラベルです。端末を識別したいときだけ `include_local_details: true` にするとLAN内IPv4と端末名を返します（接続中のMCPクライアントに共有されます）。MAC・全体の公開IP・認証情報は返しません。取得できない一覧があれば `unavailable_tables` に明示します。

## UPnP転送の期限を照会する（実機未検証）

CLIでは `python3 jcom_router.py upnp-mapping --router 192.168.1.1 --port 55000 --protocol TCP`、実機用MCPでは `read_upnp_mapping` に `{"port":55000,"protocol":"TCP"}` を渡します。外部ポートは1〜65535、プロトコルはTCPまたはUDPです。信頼できるLANで使用してください。SSDPで指定ルーターを探し、暗号化されないUPnP IGDのHTTPで送信元を限定しない転送を1件照会します。管理画面の認証情報や変更用オプションは使いません。

- `reported_lease_seconds` は機器が返した秒数です。0なら `reports_permanent: true` です。正の値から正確な失効時刻は断定できません。
- `enabled` は転送の有効状態、`internal_port` は転送先ポートです。`targets_this_host` は転送先IPがCLIまたはMCPサーバーの通信元IPと一致するかを示します。`matches_tool_label` は説明文がこのツールのプロトコル・外部ポート別の識別名と完全一致するかを示します。両方が一致しても作成者は特定できません。IPと説明文は返しません。
- UPnPエラー714のときだけ `mapping_exists: false` を返します。取得失敗や不明な形式はエラーです。送信元限定のルールや常設転送との競合、外部からの到達性は確認できません。

## 試験機能：この端末への期限付きポート転送

CLIの比較例です。指定したルーターのUPnP転送を照会します。追加と削除は別々の例で、既存転送があれば追加を拒否し、自端末宛てで識別名が一致する転送がなければ削除を拒否します。

```sh
python3 jcom_router.py preview-upnp add --router 192.168.1.1 --protocol TCP --port 55000 --internal-port 5000 --seconds 300
python3 jcom_router.py preview-upnp remove --router 192.168.1.1 --protocol TCP --port 55000
```

`preview-upnp` は常に照会のみです。`apply-upnp` も既定は比較のみです。実行には `--enable-temporary-forwarding` と `--confirm` の両方を付け、端末で管理者認証後に差分を確認し、`APPLY` と入力します。CLIでは最初の照合から認証・確認入力・送信直前の照合までが60秒以内に収まる必要があります。承認後にUPnPの接続先を再取得し、実行端末の送信元IP、サービス、制御先のいずれかが変われば送信しません。送信直前に再照会し、追加先が使用中になった場合や削除対象の内部ポート・有効状態・識別名が変わった場合は停止します。残り秒数の減少は許容し、増加や無期限への変更は拒否します。同じ内容のルールへの入れ替わりは検出できません。

CLI・MCPとも変更にはHGJ310V4 2.1.5のHTTPS管理者認証が必要です。UPnP通信自体は暗号化されません。今回のCLI書き込みは実機未検証です。

**MCPの呼び出し方法が変わりました。** 変更ツールにポート番号を直接渡す旧形式は拒否します。既にUPnPが有効で期限付きルールに対応する、自分が管理するLANだけで使用してください。実機書き込みは新しい承認手順では未検証です。

1. 実機用MCPの `preview_upnp_change` に、追加なら `{"operation":"add","protocol":"TCP","port":55000,"internal_port":5000,"seconds":300}`、削除なら `{"operation":"remove","protocol":"TCP","port":55000}` を渡します。既定は比較だけです。
2. HTTPSで起動し、`--enable-temporary-forwarding` を指定した場合だけ、差分とともに `preview_id` が返ります。転送先、ポート、期限と警告を所有者が確認し、対象の変更を明示承認した場合だけ次に進みます。
3. 同じMCPプロセスで追加は `apply_temporary_port_forward`、削除は `remove_own_port_forward` に `preview_id` と `confirm: true` だけを渡します。IDは60秒以内の1回限りです。次のUPnP変更プレビューや承認失敗でも失効します。送信直前に期限を再確認します。

承認時には実行端末の送信元IP、UPnPサービスと制御先、対象ルールを再照合します。IPや制御先URLは結果に表示しません。通信失敗時は再送せず、管理画面を確認してください。

- 開くのは1ルールずつ、CLIまたはMCPが動く端末宛てのみです。1024〜65535のポートとTCP/UDPの片方、60〜3600秒の有効期間を指定。既存ルールの上書き、人の端末への転送、UPnPの有効化、DMZ・WAN管理・ファイアウォールの変更は行いません。
- 追加の正常応答後に転送先・識別名・期限を読み直し、対象が一致して期限が0または指定秒数を超える場合に限り、削除直前にもう一度対象を照合します。内容が一致し、承認期限内の場合だけ取り消しの削除を1回送信します。照合失敗・期限切れの場合は無期限の転送が残る可能性があります。再送せず管理画面で確認してください。HGJ310V4の検証機（2.1.5）では**期限付きとして維持できず、取り消しを確認済み**です。恒久的な転送とIP予約はJ:COM公式アプリで設定してください。
- 削除前に自端末宛て・識別名の一致・内部ポート1024以上を確認します。重複項目や不明な応答では削除しません。変更応答が不明な場合は1回読み戻し、再送しません。無期限の転送が残る可能性があるため、管理画面で状態を確認してください。
- インターネットに公開してよいサービスだけを選び、所有者の明示承認を受けてください。管理者のID・パスワードそのものを書き換える機能はありません。

## CLIで実機を診断

```sh
python3 jcom_router.py status --router 192.168.1.1
```

管理者名とパスワードはターミナルで入力します。パスワードは非表示です。対応対象はHGJ310V4のみです。ファームウェアの違いによっては実機を読み取れない場合があります。

ライセンス: MIT

## 実装範囲

確認済みの読み取りはCLIの `catalog` / `get`、MCPの `list_router_operations` / `read_router_configuration` で利用できます。下表の件数は [実機応答を確認した60操作](read_catalog.json) の内訳です。[固定の追加照会20件](supplemental_reads.py) 、[ローカル指定の照会3件](scoped_reads.py)、利用者件数照会と[本人の表示言語照会](admin_language.py) は別に集計し、カタログでは合計85件を表示します。管理画面の全機能との対応は調査中です。

| カテゴリ | 実装済みの読み取り・要約 | 変更操作の対応状況 |
|---|---|---|
| system（7） | 機器情報、接続、再起動予定、日時、ファームウェア、LED、ログ | CPU・メモリ使用率と稼働時間の照会、再起動予定、タイムゾーン、夏時間、NTP同期先、ログの抽出条件の変更、更新状況・更新有無の照会、自動更新設定、本人の表示言語の照会・切替は実験対応。手動ファームウェア更新・設定バックアップ・設定復元・ログ保存・本体再起動・工場出荷時への初期化要求は個別許可制で実験対応。サーバーからの更新開始、管理アカウント変更など未実装 |
| network（9） | 接続端末、メッシュ、LAN・WAN、ポート、物理回線、Dual WAN、Qモード、モバイル | 接続端末の個別照合・表示名変更、ルーターとアクセスポイントの切替、WAN接続・切断・ブリッジ切替、WAN側IPv4接続方式・DNS・MACクローン、IPv6有効切替・LAN側IPv6方式・DHCPv6範囲、IPv4のDHCP範囲・リース時間・有効切替とサブネット縮小・固定WANでの拡大、同一サブネット内のLANアドレス変更と固定WANでの別サブネット移行を実験対応。動的WANでの移行とサブネット拡大・WAN側IPv6方式・端末種別・メッシュ設定の変更は未実装 |
| line（7） | DOCSISの周波数・チャネル・接続手順、MTAと音声回線 | 初期周波数の変更は実験対応。その他の回線設定変更は未実装 |
| wifi（4） | 無線設定、WPS、バンドステアリング、OpenSync | 別枠でメイン・ゲスト・SSID別アクセス制御・無線詳細の照会、チャネル測定と共有結果の集計、SSID別アクセス制御ルールの個別削除、Wi-Fi停止予定の追加・編集・個別削除、ゲストSSIDの個別削除・停止中で認証なしのメイン・ゲストの名前変更・非表示・端末間分離・インターネット専用設定、有効な認証なしメイン・ゲストの名前変更・表示切替・端末間分離とインターネット専用の有効化、認証なしの共通設定の名前変更・表示切替・端末間分離とインターネット専用の有効化、ゲストと無線の有効切替、Wi-Fiの単一帯域・全帯域再起動、単一帯域の設定復元・Wi-Fi全体の初期化・Wi-Fi復元要求、WPSボタンの受付開始と取消、WMM、ビームフォーミング、MU-MIMO、ビーコン・DTIM間隔、チャネル・帯域幅・出力・規格・拡張方向・802.11n保護の変更を実験対応。認証付きSSIDの名前変更、パスワード変更、WPSのPIN方式など未実装 |
| rules（14） | 常設転送、IP予約、UPnP、IP・MACフィルター、トリガー、ネットワークオプション、WOL、DDNS、DMZ、MACパススルー、ALG、RIP | IPv4・IPv6静的経路の個別削除、CLI・MCPで常設転送とIP予約の追加・限定編集・削除、DDNSの初期設定・サービス切替・ホスト名変更・サービス番号0と1の認証情報更新・番号2のトークン更新、DDNS・UPnP・ALG・VPNパススルー・WAN側Ping遮断・ICMPv6遮断・マルチキャストの切替、DMZの限定変更、IPフィルターとポートトリガーの個別操作、Wake-on-LAN、MACフィルター・パススルーの個別操作と全体切替を実験対応。MCPで期限付きUPnPの追加・自作分の削除に対応。その他の変更は未実装 |
| security（13） | リモートアクセス、ファイアウォール、VPN、保護者制限、サイト・サービス・端末管理 | OpenVPN設定保存、VPN用利用者の追加・個別削除、IPv4・IPv6アクセス制御の個別削除、リモート管理の停止・有効な管理接続のポート変更・許可元ルールの追加・編集・削除と全端末許可の解除、IPv4・IPv6ファイアウォールの有効切替・保護レベル・個別遮断、IPv4詳細ルールと保護者設定の共通ルールの個別削除、サイト・サービス・端末制限の新規登録、対象変更、時間帯変更と1件削除、サイト・サービス制限からの端末除外、分類別の有効切替、例外がない端末制限のモード変更を実験対応。例外登録中のモード変更、VPNサーバー・クライアント変更などは未実装 |
| media_qos（6） | USB、プリンター、共有フォルダー、QoS、IPTV | 共有用利用者の追加・個別削除、USB取り外し、既存の匿名共有の切替、DLNAの有効化・無効化・再スキャンは共通コードに基づく実験対応。その他の共有・優先制御の変更は未実装 |

常設設定の書き込みはモックで検証しました。実機書込は未検証です。

- [J:COM公式機種ガイド](https://cs.myjcom.jp/1626_000/articles/jcom-net/高機能wi-fiモデム仕様humax-hgj310v4/6790bebcad2e841b2e3359df)が案内する設定経路は公式アプリです。このツールのローカル診断は非公式で、ファームウェア差異があります。

---
name: jcom-router
description: J:COMのHUMAX HGJ310V4でWANの状態、IP予約とポート転送の設定状況を読み取り、TCP/UDPポート転送の設定案を作る。検証環境では明示承認されたIP予約・常設転送の新規追加にも対応。
---

- `get_router_coverage` の `screen: "all"` で管理者向け画面候補を調べ、`read_router_screen` に画面名を渡して関連情報をまとめて読む。未確認のAPI候補を実装済みと扱わない。`unavailable` の項目は未確認と伝える。
- `read_docsis_signal` で信号値と接続手順、`read_mta_status` で電話回線の受話器状態と起動手順を確認する。欠損値をゼロと扱わず、件数だけで障害原因を断定しない。
- `preview_existing_rule` で常設転送の内部ポート変更・削除、IP予約の移動・削除を確認する。`preview_router_setting` では初期周波数・再起動予定・UPnPの変更を比較する。初期周波数は事業者の指定値を確認し、再起動・回線断の可能性を先に伝える。追加や期限付き転送を代用しない。
- 日時は `DATE_TIME` で地域番号と夏時間、NTPの状態を確認する。時刻変更が予定や時間帯制限に及ぼす影響を伝え、同期先は管理画面で1始まりの番号を照合する。`LOG_ANALYSIS` は匿名化した件数と抽出条件を返す。`set_log_filter` は条件を書き換えるため、閲覧目的で自動適用しない。
- Wi-Fiは `PRIMARYWIRELESS`、`GUESTWIRELESS`、`ADVANCED_SETTING` で確認する。追加照会は実機未検証。ゲスト切替は管理画面で番号と対象を照合し、接続許可や切断の影響を説明して `set_guest_wifi` に `interface_id`、`ssid_index`、`active` を指定する。SSID名・パスワードは入力させない。
- ファイアウォールは `FIREWALL` で対象を確認し、`set_firewall_ipv4` または `set_firewall_ipv6` で有効状態、保護レベル、個別遮断のうち1項目だけを比較する。通信断や外部公開の影響を説明する。個別遮断のために自動でカスタム設定に切り替えない。
- IP・ポートフィルターは `port_ipfiltering_list` のモードとIDを管理画面で照合する。名前とIPは非表示。メニュー表示は未確認。対象が分かる場合だけ `preview_router_setting` の `add_ip_filter`、`edit_ip_filter`、`set_ip_filter`、`delete_ip_filter` で通信制限への影響を確認する。
- ALGは `alg_get` で状態を確認し、`preview_router_setting` の `set_alg` に `service`（ftp、tftp、sip、ipsec）と `active` を指定する。1件の変更でも一覧全体を送信するため、電話やVPNなどへの影響を説明し、未知の項目や差分がある場合は中止する。
- ポートトリガーは `read_router_screen` の `PORT_TRIGGERING` で確認する。`preview_router_setting` の `add_port_trigger`、`edit_port_trigger`、`set_port_trigger`、`delete_port_trigger` で1件の差分を出す。送信条件と着信許可範囲を区別し、通信に伴う外部公開の可能性を伝える。常設転送・UPnPなどとの競合時は上書きしない。全体の有効切替は未対応。
- 保護者制限の追加は `preview_router_setting` の `add_managed_site`、`add_managed_service`、`add_managed_device` を使う。指定曜日・時間帯と常時適用を区別し、適用対象や許可・拒否を推測しない。対象名は結果に出ないため入力時の対象と照合する。操作端末の遮断リスクを伝え、全体モードを変えない。承認後の送信には `apply_existing_change` を使用する。
- 保護者向け制限は `read_router_screen` で `MANAGED_SITES`、`MANAGED_SERVICES`、`MANAGED_DEVICES` を確認する。対象名は伏せられるため、所有者が対象とルールIDを照合できない場合は変更しない。`preview_router_setting` の `schedule_managed_*` は時間帯変更、`delete_managed_*` は1件削除。許可と拒否で結果が逆になるので種別と全体のモードを確認する。
- `trust_managed_site` と `trust_managed_service` の `active: true` は端末を制限から除外する。除外による制限緩和、一覧全体の送信、同時編集の危険を説明し、対象と影響の承認を得る。
- `read_router_screen` の `WOL`、`MAC_FILTERING`、`MAC_PASSTHROUGH` で対象ルールを確認し、`preview_router_setting` で差分を提示する。IDの対象が不明なら送信しない。フィルターは現在の許可・拒否モードを確認し、通信遮断やパススルーによる公開範囲の変化を説明する。
- `wake_device` は登録端末に起動を要求する操作。対象を所有者と照合して個別承認を得る。`wake_response_received` はルーターの応答、`connected_after_request` は直後の接続状態。起動成功と断定せず自動再送しない。
- 設定変更と端末起動要求は実機未検証。UPnPの自動公開、転送停止、予約移動によるアドレス変更、予定再起動による通信断など、該当する影響と変更前後を提示する。所有者がその1件を明示承認した場合だけ、専用オプション `--enable-experimental-changes` で公開された `apply_existing_change` に直近の `preview_id` と `confirm: true` を渡す。IDは同じプロセスで5分以内、1回のみ。失効・差分変更時は再確認し、結果不明時は再送しない。
- `list_router_operations` で全読み取り項目を確認し、`read_router_configuration` で必要な1件を照会する。
- IP予約・常設ルールの追加前は `preview_router_change` で差分と競合を確認する。プレビューの成功は設定保存ではない。
- `prepare_router_change` は2.1.5の管理画面で確認したリクエスト形式を実機状態（LAN・端末識別・重複・上限）と照合する。送信はできない。
- 実機接続が設定されている場合は `get_router_status` と `get_router_settings` で現在の状態を読む。IP予約と転送は有効状態・件数・上限を確認できる。認証情報や公開IPをチャットに求めない。
- `plan_port_forwarding` では対象サービスで必要なポートとプロトコルを確認し、最小限の設定案を出す。対象や数値を決めつけない。
- 既定は読み取り専用。通常の設定変更はJ:COM公式アプリを案内する。実験的な追加はHGJ310V4 2.1.5の検証環境に限り、実機書込未検証と伝える。初回IP予約では再起動、常設転送ではサービスの外部公開が起こり得る。
- まず `prepare_router_change` で照合する。`request_draft_only` の場合に限り、対象端末・LAN内IPv4・変更内容・影響を提示し、所有者からその1件の明示承認を得る。起動オプションや下書き依頼を承認と扱わない。
- `--enable-experimental-creation` で公開された `apply_router_creation` に、承認済みの `kind`、`lan_ipv4`、`confirm: true` を渡す。`reserve_ip` は現在のIPを予約する。`add_static_forward` は既存予約が必要で、承認済みの `external_port`、`internal_port`、`protocol`、`rule_label` も渡す。予約と転送は別々に承認を得る。
- `review` と `already_configured` は未送信。`applied_readback_verified` は対象一覧の差分確認済み。`write_outcome_uncertain` や通信断では保存済みの可能性がある。再送・自動取り消しをせず管理画面での確認を案内する。期限付きUPnPを代替で実行しない。
- 設定を確認した事実と外部接続の実測を分けて報告する。

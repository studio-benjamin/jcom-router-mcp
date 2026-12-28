---
name: jcom-router
description: J:COMのHUMAX HGJ310V4でWANの状態、IP予約とポート転送の設定状況を読み取り、TCP/UDPポート転送の設定案を作る。
---

- `list_router_operations` で全読み取り項目を確認し、`read_router_configuration` で必要な1件を照会する。
- IP予約・常設ルールの追加前は `preview_router_change` で差分と競合を確認する。プレビューの成功は設定保存ではない。
- `prepare_router_change` は2.1.5の管理画面で確認したリクエスト形式を実機状態（LAN・端末識別・重複・上限）と照合する。送信はできない。
- 実機接続が設定されている場合は `get_router_status` と `get_router_settings` で現在の状態を読む。IP予約と転送は有効状態・件数・上限を確認できる。認証情報や公開IPをチャットに求めない。
- `plan_port_forwarding` では対象サービスで必要なポートとプロトコルを確認し、最小限の設定案を出す。対象や数値を決めつけない。
- 実機変更はこのMCPでは行わない。J:COM公式アプリを案内し、初回のIP予約で再起動する場合があると先に伝える。
- 設定を確認した事実と外部接続の実測を分けて報告する。

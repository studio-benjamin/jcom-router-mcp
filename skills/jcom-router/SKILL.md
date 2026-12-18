---
name: jcom-router
description: HGJ310V4でRemioの直接接続に必要な条件を調べ、J:COMアプリでのポート転送手順を作る。設定変更はしない。
---

- まず同じWi-Fiではなく外部回線から接続した際に中継のままか確認。
- ローカルの `plan_remio_port_forward` MCPツール、または `python3 jcom_router.py plan` で手順を出す。どちらもネットワーク接続なし。
- 診断が必要なら、利用者の管理下にあるLANで、利用者のターミナルから `python3 jcom_router.py status --router <ルーターのLAN IPv4>` を実行する。HTTPしか使えない場合は信頼する自宅LAN内だけで `--http` を付ける。秘密の値をチャットで受け取らない。
- ポート追加・IP予約は公式アプリを案内し、IP予約で再起動する場合があると先に伝える。UDPとTCPを両方開けたり、DMZ・WAN側のルーター管理を有効にしたりしない。
- 最終確認は接続元のWi-Fiを切り、Remioの接続情報が「直接」になったこと。設定済みと接続確認済みは分けて報告する。

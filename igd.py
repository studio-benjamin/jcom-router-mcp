"""Small UPnP IGD client pinned to an explicitly configured LAN gateway."""
import ipaddress
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SERVICES = tuple(f"urn:schemas-upnp-org:service:{name}:{v}"
                 for name in ("WANIPConnection","WANPPPConnection") for v in (2,1))
ENV = "http://schemas.xmlsoap.org/soap/envelope/"

class Fault(RuntimeError):
    def __init__(self, code):
        self.upnp_code = code
        super().__init__(f"ルーターがUPnP操作を拒否しました（{code}）。")

def node(element, field):
    return next((x.text or "" for x in element.iter() if x.tag.rsplit("}",1)[-1] == field), "")

def parse(raw):
    if b"\x00" in raw or re.search(br"<!\s*(doctype|entity)", raw, re.I) or len(raw) > 131072:
        raise RuntimeError("対応外のUPnP応答です。")
    try:
        return ET.fromstring(raw)
    except ET.ParseError:
        raise RuntimeError("UPnP応答を読み取れません。") from None

def soap_payload(root, tag):
    bodies = root.findall(f"{{{ENV}}}Body")
    if (root.tag != f"{{{ENV}}}Envelope" or len(bodies) != 1
            or len(bodies[0]) != 1 or bodies[0][0].tag != tag):
        raise RuntimeError("UPnPの応答形式を確認できません。")
    return bodies[0][0]


class IGD:
    def __init__(self, gateway, opener):
        self.gateway, self.opener = gateway, opener
        self.local, self.service, self.control = self.discover()

    def same_gateway(self, url):
        u = urllib.parse.urlsplit(url)
        if (u.scheme != "http" or u.hostname != self.gateway or u.username is not None
            or u.password is not None or u.fragment):
            raise RuntimeError("設定したLANルーター以外への接続は行いません。")
        return url

    def discover(self):
        search = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\n"
                  'MAN: "ssdp:discover"\r\nMX: 1\r\n'
                  "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n").encode()
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
                route.connect((self.gateway, 1900))
                local = str(ipaddress.IPv4Address(route.getsockname()[0]))
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.bind((local,0))
                if local == self.gateway:
                    raise RuntimeError("クライアントのLAN IPを特定できません。")
                s.settimeout(2)
                s.sendto(search,(self.gateway,1900))
                end = time.monotonic() + 2
                while time.monotonic() < end:
                    data, source=s.recvfrom(8192)
                    if source[0] != self.gateway:
                        continue
                    pkt=data.decode("ascii", "replace")
                    match = re.search(r"^location:\s*(\S+)\s*$", pkt, re.M|re.I)
                    if match and pkt.startswith("HTTP/1.1 200"):
                        desc = self.same_gateway(match.group(1))
                        break
                else:
                    raise RuntimeError("対象ルーターのUPnPが応答しません。")
            with self.opener.open(desc, timeout=4) as f:
                root = parse(f.read(131073))
        except (OSError, ValueError):
            raise RuntimeError("対象ルーターのUPnPに接続できません。") from None
        for svc in root.iter():
            if svc.tag.rsplit("}",1)[-1] != "service":
                continue
            kind = node(svc, "serviceType")
            if kind in SERVICES:
                href = node(svc, "controlURL")
                if href:
                    return local, kind, self.same_gateway(urllib.parse.urljoin(desc, href))
        raise RuntimeError("UPnP IGDのポート転送機能が見つかりません。")

    def send(self, action, fields):
        e = ET.Element(f"{{{ENV}}}Envelope", {f"{{{ENV}}}encodingStyle":"http://schemas.xmlsoap.org/soap/encoding/"})
        b = ET.SubElement(e, f"{{{ENV}}}Body")
        op = ET.SubElement(b, f"{{{self.service}}}{action}")
        for k,v in fields.items():
            ET.SubElement(op,k).text = str(v)
        req = urllib.request.Request(self.control, data=ET.tostring(e,encoding="utf-8"),
                headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction":f'"{self.service}#{action}"'})
        try:
            with self.opener.open(req,timeout=4) as res:
                raw=res.read(131073)
        except urllib.error.HTTPError as exc:
            with exc:
                raw = exc.read(131073)
            try:
                fault = soap_payload(parse(raw), f"{{{ENV}}}Fault")
                control = "{urn:schemas-upnp-org:control-1-0}"
                codes = fault.findall(f"detail/{control}UPnPError/{control}errorCode")
                if (exc.code != 500 or len(codes) != 1 or len(codes[0])
                        or not re.fullmatch(r"[0-9]{3}", codes[0].text or "")):
                    raise ValueError()
                code = int(codes[0].text)
            except (ValueError,RuntimeError):
                raise RuntimeError(f"UPnP HTTP {exc.code}。") from None
            raise Fault(code) from None
        except OSError:
            raise RuntimeError("UPnPの応答を確認できません。再実行せず現在のルールを確認してください。") from None
        return parse(raw)

    @staticmethod
    def fields(port, protocol):
        return {"NewRemoteHost":"", "NewExternalPort":port, "NewProtocol":protocol}

    def get(self, port, protocol):
        try:
            return self.send("GetSpecificPortMappingEntry",self.fields(port,protocol))
        except Fault as exc:
            if exc.upnp_code == 714:
                return None
            raise

    def inspect_mapping(self, port, protocol):
        """Read one wildcard-remote mapping. Never expose its client or description."""
        result = {"external_port": port, "protocol": protocol, "changes_applied": False,
                  "external_reachability_tested": False}
        entry = self.get(port, protocol)
        if entry is None:
            return dict(result, mapping_exists=False)
        response = soap_payload(entry, f"{{{self.service}}}GetSpecificPortMappingEntryResponse")
        invalid = "UPnP転送の応答形式を確認できません。再送せず管理画面で確認してください。"
        if any(len(child) for child in response):
            raise RuntimeError(invalid)

        def field(name):
            fields = [x for x in response if x.tag.rsplit("}", 1)[-1] == name]
            if len(fields) != 1 or fields[0].tag not in (name, f"{{{self.service}}}{name}"):
                raise RuntimeError(invalid)
            return fields[0].text or ""

        description = field("NewPortMappingDescription")
        client = field("NewInternalClient")
        internal = field("NewInternalPort")
        lease = field("NewLeaseDuration")
        enabled = field("NewEnabled")
        try:
            ipaddress.IPv4Address(client)
        except ValueError:
            raise RuntimeError(invalid) from None
        if (not re.fullmatch(r"[0-9]{1,5}", internal) or not 1 <= int(internal) <= 65535
                or not re.fullmatch(r"[0-9]{1,10}", lease) or int(lease) > 4294967295
                or enabled not in ("0", "1", "true", "false")):
            raise RuntimeError(invalid)
        return dict(result, mapping_exists=True, internal_port=int(internal),
                    matches_tool_label=description == f"jcom-router-mcp-{protocol}-{port}",
                    enabled=enabled in ("1", "true"), targets_this_host=client == self.local,
                    reported_lease_seconds=int(lease), reports_permanent=int(lease) == 0)

    @staticmethod
    def check_deadline(deadline):
        if deadline is not None and time.monotonic() >= deadline:
            raise ValueError("期限付き転送の確認期限が切れました。")

    def add_mapping(self, port, protocol, internal_port, seconds, *, deadline=None):
        if type(seconds) is not int or not 60 <= seconds <= 3600:
            raise ValueError("期限は60〜3600秒に限定しています。")
        if self.get(port,protocol) is not None:
            raise RuntimeError("そのポートには既存ルールがあるため上書きしません。")
        args = self.fields(port,protocol)
        args.update({"NewInternalPort":internal_port,"NewInternalClient":self.local,"NewEnabled":1,
                     "NewPortMappingDescription":f"jcom-router-mcp-{protocol}-{port}","NewLeaseDuration":seconds})
        self.check_deadline(deadline)
        current = self._send_and_read("AddPortMapping", args, port, protocol)
        if (not current["mapping_exists"] or not current["targets_this_host"]
                or current["internal_port"] != internal_port or not current["matches_tool_label"]):
            raise RuntimeError("追加後のルールを確認できません。再実行せず設定をご確認ください。")
        lease = current["reported_lease_seconds"]
        if not 0 < lease <= seconds:
            try:
                self.remove_own_mapping(port, protocol, expected=current, deadline=deadline)
            except (RuntimeError, ValueError):
                raise RuntimeError("期限付き転送の取り消しを確認できません。無期限に残る可能性があります。再送せず管理画面で確認してください。") from None
            raise RuntimeError("この機器では期限付きポート転送を確認できないため、追加は取り消しました。")
        if not current["enabled"]:
            raise RuntimeError("追加後のルールが無効です。再送せず管理画面で確認してください。")
        return {"changes_applied":True,"external_port":port,"internal_port":internal_port,
                "protocol":protocol,"remaining_seconds":lease,"verified":True}

    def _send_and_read(self, action, args, port, protocol):
        failed = False
        try:
            reply = self.send(action, args)
            ack = soap_payload(reply, f"{{{self.service}}}{action}Response")
            if len(ack) or (ack.text or "").strip():
                failed = True
        except RuntimeError:
            failed = True
        try:
            current = self.inspect_mapping(port, protocol)
        except RuntimeError:
            raise RuntimeError("UPnP変更後の照合に失敗しました。再送せず管理画面で確認してください。") from None
        if failed:
            raise RuntimeError("UPnP変更の応答が不明です。再送せず管理画面で確認してください。")
        return current

    def _delete_and_check(self, port, protocol):
        current = self._send_and_read("DeletePortMapping", self.fields(port, protocol), port, protocol)
        if current["mapping_exists"]:
            raise RuntimeError("削除を確認できません。再実行せず設定を確認してください。")

    @staticmethod
    def check_removal(current):
        if (not current["mapping_exists"] or not current["targets_this_host"]
                or not current["matches_tool_label"] or current["internal_port"] < 1024):
            raise RuntimeError("転送先または当ツールの識別名を確認できないため、削除しません。")

    def remove_own_mapping(self, port, protocol, *, expected=None, deadline=None):
        current = self.inspect_mapping(port, protocol)
        if not current["mapping_exists"] and expected is None:
            return {"changes_applied": False, "mapping_exists": False}
        self.check_removal(current)
        if expected is not None:
            lease = current["reported_lease_seconds"]
            if lease > expected["reported_lease_seconds"] or current != dict(expected, reported_lease_seconds=lease):
                raise RuntimeError("確認後に転送内容が変わったため、削除しません。")
        self.check_deadline(deadline)
        self._delete_and_check(port, protocol)
        return {"changes_applied": True, "mapping_exists": False, "verified": True}

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""扫描局域网里的 Jellyfin 服务器（只读发现，不写入、不取任何媒体内容）。

两种方式互补：
  1. Jellyfin 官方 UDP 发现：向 255.255.255.255:7359 广播
     ``who is JellyfinServer?``，服务器会在同一端口回 Address。
  2. 常见地址直连：本机网关网段 + localhost，请求 /System/Info/Public
     （公开接口，不需要 token），确认是 Jellyfin 后收录。

只返回地址候选，供 GUI 配置向导展示；不做刮削、不读影片元数据。
"""

import ipaddress
import json
import re
import socket
import urllib.request

DISCOVERY_PORT = 7359
PUBLIC_INFO_PATH = "/System/Info/Public"

# 局域网探测必须直连：系统里若设置了 HTTP_PROXY（如 Clash），urllib 默认会把
# 192.168.x.x 也发给代理，导致明明同网段却「未自动发现」。这里显式禁用代理。
_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_json(url, timeout=0.6):
    try:
        with _DIRECT_OPENER.open(url, timeout=timeout) as r:
            raw = r.read()
        data = json.loads(raw) if raw.strip() else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return None


def udp_discover(timeout=2.5):
    """广播官方发现包，收集回复里的 Address。"""
    found = {}
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.5)
        try:
            sock.sendto(b"who is JellyfinServer?", ("255.255.255.255", DISCOVERY_PORT))
        except Exception:
            try:
                sock.sendto(b"who is JellyfinServer?", ("127.0.0.1", DISCOVERY_PORT))
            except Exception:
                return []
        deadline = __import__("time").time() + timeout
        while __import__("time").time() < deadline:
            try:
                payload, addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except Exception:
                break
            text = payload.decode("utf-8", "ignore")
            try:
                info = json.loads(text)
            except Exception:
                m = re.search(r"https?://[^\s\"']+", text)
                info = {"Address": m.group(0) if m else ""}
            address = str(info.get("Address") or "").strip()
            name = str(info.get("Name") or "").strip()
            if address:
                if not address.startswith("http"):
                    address = "http://" + address
                address = address.rstrip("/")
                found[address] = {
                    "url": address, "name": name,
                    "source": "udp", "host": addr[0] if addr else "",
                }
    except Exception:
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass
    return list(found.values())


def _local_subnet_hosts():
    """推断本机所在 /24 网段，返回 (网关附近 + 常见主机) 的少量候选。"""
    hosts = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "127.0.0.1"
    try:
        net = ipaddress.ip_network(local_ip + "/24", strict=False)
        base = int(net.network_address)
        # 只探网关段前后少量地址 + 本机，避免整段扫描
        for offset in list(range(1, 6)) + [100, 101, 145, 150, 200, 254]:
            ip = base + offset
            if ip == base:
                continue
            host = str(ipaddress.IPv4Address(ip))
            if host != local_ip:
                hosts.add(host)
        hosts.add(local_ip)
    except Exception:
        hosts.add("127.0.0.1")
    return sorted(hosts)


def probe_direct(timeout=0.6, extra_hosts=None):
    """直连候选地址的 8096 端口，用公开接口确认是 Jellyfin。"""
    found = {}
    hosts = _local_subnet_hosts()
    for h in (extra_hosts or []):
        h = str(h).strip()
        if h:
            hosts.insert(0, h)
    for host in hosts:
        url = "http://%s:8096" % host
        info = _http_json(url + PUBLIC_INFO_PATH, timeout=timeout)
        if info and ("Version" in info or "ServerName" in info or "Id" in info):
            found[url] = {
                "url": url,
                "name": str(info.get("ServerName") or ""),
                "version": str(info.get("Version") or ""),
                "source": "probe", "host": host,
            }
    return list(found.values())


def discover(timeout=2.5, probe_timeout=0.6, extra_hosts=None):
    """综合发现，按 URL 去重，UDP 结果优先。"""
    merged = {}
    for item in probe_direct(timeout=probe_timeout, extra_hosts=extra_hosts):
        merged[item["url"]] = item
    for item in udp_discover(timeout=timeout):
        url = item["url"]
        if url in merged:
            merged[url].update({k: v for k, v in item.items() if v and k != "source"})
        else:
            # UDP 给的地址也确认一次，避免广播噪音
            info = _http_json(url + PUBLIC_INFO_PATH, timeout=probe_timeout)
            if info and ("Version" in info or "ServerName" in info or "Id" in info):
                merged[url] = item
    return sorted(merged.values(), key=lambda x: x["url"])


def main():
    print("正在扫描局域网 Jellyfin ...")
    for item in discover():
        print("  %s  %s (%s)" % (
            item["url"], item.get("name") or "-", item.get("source")
        ))
    print("扫描完成（只读探测，未写入任何数据）")


if __name__ == "__main__":
    main()

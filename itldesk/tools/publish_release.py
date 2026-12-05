#!/usr/bin/env python3
"""Publica uma versão do UnityDesk para a atualização automática do app.

Copia os instaladores para releases/v<versão>/, gera unitydesk-update.json com
tamanho e sha256 de cada um e assina com a chave ed25519 do servidor (o app só
aceita a atualização se a assinatura bater com a chave pública embutida nele).

  publish_release.py 1.6.2 UnityDesk-1.6.2-x64.exe UnityDesk-1.6.2-x64.msi UnityDesk-1.6.2-amd64.deb
      prepara a versão (o app ainda não vê)
  publish_release.py 1.6.2 --activate
      passa a oferecer a versão aos apps e troca os instaladores do site
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = "/opt/itldesk/itldesk"
RELEASES = os.path.join(BASE, "releases")
DOWNLOADS = os.path.join(BASE, "downloads")
OLD_INSTALLERS = "/opt/itldesk-old-installers"
KEY = "/opt/itldesk/update-signing/update_ed25519.pem"
KEY_ID = "2026-unitydesk-main"
CONTEXT = b"UnityDesk update metadata v1\n"  # igual a UPDATE_METADATA_SIGNATURE_CONTEXT no app
METADATA = "unitydesk-update.json"

# formatos que o app sabe instalar sozinho (Linux: só o aviso, instalação manual)
FORMATS = {".exe": ("windows", "x86_64", "exe"), ".msi": ("windows", "x86_64", "msi")}


def host():
    with open(os.path.join(BASE, ".env"), encoding="utf-8") as fh:
        for line in fh:
            if line.startswith("ITLDESK_HOST="):
                return line.split("=", 1)[1].strip()
    sys.exit("ITLDESK_HOST não encontrado no .env")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def openssl_sign(data):
    with tempfile.NamedTemporaryFile() as tmp:
        tmp.write(data)
        tmp.flush()
        sig = subprocess.run(["openssl", "pkeyutl", "-sign", "-inkey", KEY, "-rawin", "-in", tmp.name],
                             check=True, capture_output=True).stdout
        pub = subprocess.run(["openssl", "pkey", "-in", KEY, "-pubout"], check=True, capture_output=True).stdout
        with tempfile.NamedTemporaryFile() as pubf, tempfile.NamedTemporaryFile() as sigf:
            pubf.write(pub)
            pubf.flush()
            sigf.write(sig)
            sigf.flush()
            subprocess.run(["openssl", "pkeyutl", "-verify", "-pubin", "-inkey", pubf.name, "-rawin",
                            "-in", tmp.name, "-sigfile", sigf.name], check=True, capture_output=True)
    if len(sig) != 64:
        sys.exit("assinatura inesperada")
    return sig


def prepare(version, files):
    tag = f"v{version}"
    dest = os.path.join(RELEASES, tag)
    os.makedirs(dest, exist_ok=True)
    artifacts = []
    for src in files:
        name = os.path.basename(src)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name) or version not in name:
            sys.exit(f"nome inválido (precisa conter {version}): {name}")
        shutil.copyfile(src, os.path.join(dest, name))
        fmt = FORMATS.get(os.path.splitext(name.lower())[1])
        if fmt:
            path = os.path.join(dest, name)
            artifacts.append({"platform": fmt[0], "arch": fmt[1], "format": fmt[2],
                              "url": f"https://{host()}/releases/{tag}/{name}", "file_name": name,
                              "size": os.path.getsize(path), "sha256": sha256(path)})
    if not artifacts:
        sys.exit("nenhum instalador .exe/.msi informado")
    metadata = json.dumps({
        "schema_version": 1, "app": "unitydesk", "package_id": "unitydesk",
        "version": version, "release_id": tag,
        "published_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signature_key_id": KEY_ID, "artifacts": artifacts,
    }, indent=2).encode()
    signature = {"schema_version": 1, "algorithm": "ed25519", "key_id": KEY_ID,
                 "signature": base64.b64encode(openssl_sign(CONTEXT + metadata)).decode()}
    with open(os.path.join(dest, METADATA), "wb") as fh:
        fh.write(metadata)
    with open(os.path.join(dest, METADATA + ".sig"), "w", encoding="utf-8") as fh:
        json.dump(signature, fh)
    for name in sorted(os.listdir(dest)):
        print(f"{tag}/{name}")
    print(f"pronto; para oferecer aos apps: {sys.argv[0]} {version} --activate")


def activate(version):
    tag = f"v{version}"
    dest = os.path.join(RELEASES, tag)
    if not os.path.isfile(os.path.join(dest, METADATA + ".sig")):
        sys.exit(f"{tag} não foi preparada")
    os.makedirs(OLD_INSTALLERS, exist_ok=True)
    for name in os.listdir(DOWNLOADS):
        if name.startswith("UnityDesk-") and version not in name:
            shutil.move(os.path.join(DOWNLOADS, name), os.path.join(OLD_INSTALLERS, name))
    for name in os.listdir(dest):
        if name.startswith("UnityDesk-") and not os.path.exists(os.path.join(DOWNLOADS, name)):
            shutil.copyfile(os.path.join(dest, name), os.path.join(DOWNLOADS, name))
    tmp = os.path.join(RELEASES, ".latest.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(tag + "\n")
    os.replace(tmp, os.path.join(RELEASES, "latest"))
    print(f"apps passam a ver {tag}; site: {sorted(os.listdir(DOWNLOADS))}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("version")
    ap.add_argument("files", nargs="*")
    ap.add_argument("--activate", action="store_true")
    args = ap.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        sys.exit("versão deve ser no formato 1.6.2")
    if args.activate:
        activate(args.version)
    else:
        prepare(args.version, args.files)


if __name__ == "__main__":
    main()

# Übergabe: E-Rechnung Studio – Bereitstellung auf dem VPS

Stand: 2026-12-16. Fortsetzung in einer lokalen Claude-Code-Sitzung (mit SSH-Zugang zum VPS).

## Was fertig ist

- App im Ordner `erechnung/` (Branch `claude/nice-tesla-wu9uvj`): PDF einlesen, prüfen, XRechnung 3.0 / ZUGFeRD EN 16931 / ZIP erzeugen.
- Validierung vor jeder Auslieferung mit Mustang 2.27.0 (veraPDF, Schematron). Beide Testexporte gültig, siehe `pruefberichte/2026-12-15/README.md`.
- 84 pytest-Tests und ein Browser-Ende-zu-Ende-Test bestehen, lokal, im Docker-Image und über Caddy mit HTTPS und Login.
- Öffentliche Variante: `compose.public.yaml` und `Caddyfile` (Let's Encrypt, Basic-Auth vor der ganzen Seite, kein Access-Log).
- Einrichtungsskript `pruefung/vps_einrichten.sh`: Docker, ufw, Deploy-Key, `.env`, Start und Prüfungen von außen.

## Was noch zu tun ist

1. Per SSH auf den VPS (Ubuntu/Debian, IONOS). Der Benutzer braucht sudo-Rechte (`sudo -v`). Wenn nicht: als root `usermod -aG sudo <benutzer>`.
2. DNS: A-Eintrag `rechnung.<domain>` auf die IP des VPS (bei IONOS: Domains & SSL → DNS).
3. Skript auf den VPS kopieren und dort ausführen:
   `scp erechnung/pruefung/vps_einrichten.sh <benutzer>@<vps>:` dann `ssh -t <benutzer>@<vps> bash vps_einrichten.sh`.
   Das Skript fragt interaktiv nach Domain, E-Mail, Login und Passwort. **Das Passwort tippt die Person selbst**; es wird nicht im Chat genannt und nicht geloggt.
   Den Deploy-Key (öffentlicher Teil) trägt die Person bei GitHub ein: Settings → Deploy keys, ohne Schreibrecht.
4. Abnahme: `https://rechnung.<domain>` verlangt einen Login (401 ohne Anmeldung), `http://` leitet um, Port 8501 ist nur lokal gebunden, und ein echter Export funktioniert nach dem Login im Browser. Erst danach gilt die Bereitstellung als fertig.
5. Optional: KoSIT-Validator mit `pruefung/kosit_einrichten.sh` einrichten (die offizielle XRechnung-Konfiguration ist noch ungeprüft) und in `compose.yaml` einbinden (auskommentierter Block).
6. Optional: SSH härten (`PermitRootLogin no`, `PasswordAuthentication no`). Dabei eine zweite Sitzung offen lassen, damit man sich nicht aussperrt.

## Regeln

- Keine Passwörter, Hashes, privaten Schlüssel, `.env` oder echten Rechnungen in Git, Logs oder Chat.
- Kein Tailscale Funnel, Port 8501 nicht öffentlich freigeben.
- Vor jeder Änderung am Server kurz sagen, was passiert. Keine fertige Bereitstellung behaupten ohne verifizierten Zugriff.

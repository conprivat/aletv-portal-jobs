# AleTV Portal Jobs

Automatische Hintergrund-Jobs für das AleTV-Portal — laufen auf GitHub-Servern,
kein PC nötig.

| Workflow | Wann | Was |
|---|---|---|
| `EPG update` | täglich 04:30 (CET) | Baut den TV-Guide aus den XMLTV-Quellen und lädt ihn zu `POST /admin/epg` |
| `Stream check` | täglich 03:15 (CET) | Prüft alle Sender (erreichbar, Playlist, Segment, Tonspur) → `iptv_v2.m3u` + `iptv_report_v2.csv` als Artifact |

## Secrets (Settings → Secrets and variables → Actions)
- `ADMIN_KEY` — Admin-Key des Portal-Workers (`X-Admin-Key`)
- `GIST_TOKEN` — GitHub-Token mit `gist`-Recht (für das Playlist-Update)
- `GIST_ID` — ID des geheimen Gists (`11d3b859c8a5d031fbcd8ce9a7606197`)

## Variable
- `STREAM_UPLOAD` — `1` = Stream-Check lädt die neue Playlist in den Gist; Standard (leer) = **nur Bericht**.
  Erst setzen, wenn der Vergleich PC↔GitHub (Geo-Unterschiede!) passt.

## Hinweise
- GitHub-Runner stehen im Ausland → manche Sender (Geo-Sperren) können dort anders
  antworten als in Deutschland. Deshalb ist der Upload anfangs aus.
- `scripts/stream_check.py` = Kopie von `build_iptv_v2.py` (Probe + Playlist-Bau,
  Token/ID aus Secrets, `--no-upload` = Gist nicht anfassen).
- `scripts/epg_build.py` = Kopie aus dem Portal-Worker (ADMIN_KEY aus Secrets).

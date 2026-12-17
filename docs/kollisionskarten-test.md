# Kollisionskarten für 0220 prüfen

Falsestep Marsh hat die Map-ID `0220`. Die vorhandene `Maps/0220_height.png` ist bereits eine binäre Kollisionsmaske. Sie ist pixelgleich mit der Basismaske aus dem geprüften Dump. Schwarz markiert Hindernisse, Weiß begehbare Zellen.

## 1. Den Branch öffnen

Wenn du das Paket aus dem Chat verwendest, entpacke es in Downloads. Setze `$Paket` auf den entpackten Ordner und öffne PowerShell im vorhandenen Repository. Mit `git status --short` siehst du vor dem Wechsel, ob dort eigene Änderungen liegen.

```powershell
$Paket = Join-Path $env:USERPROFILE 'Downloads\Albion-Kollisionskarten-Branch'
git fetch origin main
git fetch "$Paket\Albion-Kollisionskarten-Branch.bundle" refs/heads/feature/collision-maps:refs/heads/feature/collision-maps
git switch feature/collision-maps
```

In einer Arbeitskopie, in der der Branch bereits vorhanden ist, reicht `git switch feature/collision-maps`.

## 2. Den vorbereiteten Test ausführen

Die Vergleichsmaske im Paket schaltet im Slot `instanceslot_20` nur Route 05 von `on` auf `off`. Die Testkombination stammt aus den möglichen Layern des XML-Dumps. Den gerade aktiven Zustand im Spiel musst du separat feststellen.

```powershell
python -m pip install Pillow
python -m ass_radar.map_check --zone 0220 --compare "$Paket\0220-route05-off.png" --start -81.5 -254.5 --goal -81.5 -214.5
```

Der Befehl lädt zuerst die Repo-Maske A und dann die angegebene Maske B für dieselbe Map-ID. Er baut aus beiden Dateien das Weggitter mit dem vorhandenen Pathfinding-Code und berechnet dieselbe Strecke. Das Ergebnis ist ein lokaler Testbericht.

| Ausgabe | Erwarteter Wert |
|---|---:|
| `maskPixels` | `[830, 830]` |
| `changedCells` | 470 |
| `newlyBlocked` | 327 |
| `newlyWalkable` | 143 |
| `routeChanged` | `true` |
| `routes.A.lengthWorldUnits` | 40,00 |
| `routes.B.lengthWorldUnits` | 44,14 |

Wenn die Werte stimmen, lädt die Kartenauswahl die andere Maske auch innerhalb von `0220`. Das Weggitter berücksichtigt die Änderung. `null` für die Weglänge bedeutet, dass der Test mit diesen Endpunkten und dem vorhandenen A*-Suchlimit keinen Weg liefert.

## 3. Die Vergleichsmaske aus dem Dump neu erzeugen

Für den vorbereiteten Test kannst du diesen Schritt überspringen. Wenn du eine eigene Variante prüfen willst, brauchst du den entpackten XML-Dump. In `$Dump` müssen die Ordner `cluster` und `templates` liegen. Das Paket enthält den lokalen Generator, eine Zonenmarke und die Layout-Datei für Route 05.

```powershell
$Dump = 'C:\Pfad\zum\ao-bin-dumps'
$Ausgabe = Join-Path $Paket 'Masks-Route05-Off'
python -m pip install numpy Pillow
python "$Paket\generator\albion_kollisionsbruecke.py" build "$Paket\generator\0220-zone.json" --data-dir "$Dump" --layout "$Paket\generator\0220-route05-off.json" --output-dir "$Ausgabe"
python -m ass_radar.map_check --zone 0220 --compare "$Ausgabe\0220.png" --start -81.5 -254.5 --goal -81.5 -214.5
```

Die Datei `0220-zone.json` setzt für den lokalen Lauf die Zone. Die Layout-Datei ersetzt `Layer_02` durch `Layer_01` im Gelände-Template. Verwende denselben Dump-Stand, dieselben Weltgrenzen und die gleiche Rasterauflösung für einen reproduzierbaren Vergleich. [Geprüfter Dump-Stand](https://github.com/ao-data/ao-bin-dumps/tree/d277a5cf8a76535f1dccadbf35b36350ae2665aa)

## 4. Die Karte im Spiel abgleichen

Vergleiche die Stelle um `X=-81, Z=-235` in Falsestep Marsh mit dem sichtbaren Weg. In der 830 × 830 Pixel großen Maske läuft die Teststrecke in Spalte 333 von Zeile 160 bis 200, vom linken oberen Bildrand aus gezählt und bei null beginnend. Prüfe, ob die Strecke gerade durchgeht oder einen Umweg braucht. Halte den Clientstand und den beobachteten Zustand fest. Erst die Beobachtung belegt, welche Maske in dieser Sitzung passt.

Für die automatische Auswahl fehlt danach noch die verifizierte Feldzuordnung. Nutze dafür die [Anleitung zum Vergleich dekodierter Aufzeichnungen](cluster-layout-tests.md). Vom bestätigten Layout hängt die Auswahl der Kollisionsmaske ab. Ändert es sich innerhalb derselben Map-ID, braucht der spätere Aufrufer eine neue Layout-Revision für Maske und Weggitter.

## 5. Den Arbeitsbranch veröffentlichen

Wenn dein GitHub-Konto Schreibzugriff auf `origin` hat, führe aus.

```powershell
git push -u origin feature/collision-maps
```

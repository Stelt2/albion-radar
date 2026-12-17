# Felder für die dynamischen Slots in 0220

Prüfe zuerst den [lokalen Test mit zwei Kollisionsmasken](kollisionskarten-test.md). Damit funktionieren Maskenauswahl und Routenvergleich schon mit einer ausdrücklich gewählten Variante.

Für die Feldzuordnung braucht es dekodierte Aufzeichnungen aus einer dafür freigegebenen Quelle und einen belegten sichtbaren Zustand. Vorhandene Aufzeichnungen reichen, falls sie beide Zustände mit den zugehörigen Meldungen abdecken. Eine neue Spielbeobachtung liefert bei Bedarf die sichtbare Referenz.

Für Client `1.32.050.348616` sind `604 DynamicTemplate` und `605 DynamicTemplateForcedStateChange` die passenden Eventnamen. `Join` als Response `2` bestätigt die Zone über Parameter `8`. `ChangeCluster` als Response `41` kündigt das Ziel über Parameter `0` an. Ein lokaler `marker_snapshot_v1` liefert die Zonenkennung. Für den Vergleich kommen die Feldwerte aus den dekodierten Events.

Die Teständerung von Route 05 gehört zum Gelände-Template im Slot `instanceslot_20`. Ein Wechsel des dynamischen Templates am Slot `instanceslot_00` ist eine eigene Beobachtung. Prüfe für beide Änderungen separat, ob die Vergleichsdaten dieselbe Stelle und das beobachtete Layout abdecken. Die Eventnamen belegen noch keine Zuordnung zur Routenauswahl.

| Datei | Beobachtung im normalen Client |
|---|---|
| `a1.jsonl` | `0220` mit einem sichtbaren Zustand am gleichen Slot, etwa `instanceslot_00`. |
| `a2.jsonl` | Derselbe sichtbare Zustand mit einer unabhängigen Beobachtung, etwa nach erneutem Eintritt. |
| `b1.jsonl` | Eine beobachtete Änderung am selben Slot. Halte Template oder aktiven Zustand fest. |
| `b2.jsonl` | Optional eine Wiederholung von B zur Kontrolle sitzungsabhängiger Felder. |

Notiere pro Export den Clientstand, den Slot und den sichtbaren Zustand vor Ort. Für `604` sind vergleichbare Fenster beim Eintritt oder beim Erscheinen des Slots sinnvoll. Bei `605` trenne die beobachteten Übergänge nach Zielzustand. Ein fehlendes Event in einem Vergleichsfenster sagt zunächst nur, dass der Eintrag für diesen Vergleich fehlt.

Führe den Auswerter im Repo aus.

```powershell
python -m ass_radar.cluster_layout_probe --zone 0220 --a a1.jsonl a2.jsonl --b b1.jsonl
```

Jede Datei kann ein JSON-Objekt, eine JSON-Liste oder geordnete JSONL-Einträge enthalten. Der Auswerter übernimmt die Zone aus einem Join, einem Snapshot oder einer ausdrücklich annotierten `mapId` am Event. Nach einer Wechselantwort wartet er auf einen neuen Zonenbeleg. Bei einem bereits auf `0220` eingegrenzten Ausschnitt kann am Anfang eine bestätigte Zonenmarke stehen.

```jsonl
{"zone":{"mapId":"0220"}}
{"kind":"event","code":0,"parameters":{"252":604,"9":"synthetischer Testwert"}}
```

Das ist ein künstliches Formatbeispiel. Die Feldnummer `9` hat darin keine besondere Bedeutung. Wenn der dekodierte Ausschnitt den Slot direkt als Zeichenfolge enthält, begrenzt `--slot instanceslot_00` den Vergleich auf diese Meldungen.

- `candidate` kennzeichnet ein Feld mit stabilen beobachteten Werten innerhalb von A und B und einem Unterschied zwischen A und B.
- `varies_within_state` kennzeichnet Felder, die sich schon bei der Wiederholung eines sichtbaren Zustands ändern.
- `countsA` und `countsB` zeigen die verfügbaren Meldungen im jeweiligen Export. Vergleiche möglichst dieselben Slots und Beobachtungsfenster.
- `single_control` weist auf einen einzelnen A-Export hin. Eine Wiederholung verbessert die Aussage.
- Der Bericht enthält Parameternummern, Typen und die Stabilität pro Zustand. Die Werte werden lokal verglichen.

Bestätige die Feldbedeutung mit der beobachteten Szene und einem weiteren Zustandswechsel. Erst daraus lässt sich eine Zuordnung von Slot-ID, Template-Referenz und aktivem Zustand ableiten. Aus der verifizierten Zuordnung entsteht die Slot- und Layer-Auswahl für den Kollisionsgenerator. Für Änderungen innerhalb von `0220` kann anschließend eine Layout-Revision die Maske und das berechnete Weggitter ungültig machen. Die Map-ID bleibt bei solchen Änderungen gleich. Der lokale Zonenwechselzähler steigt bei einer anderen Map-ID.

[Zonen-Routing](../ass_radar/mobile_core.py) · [Bestehende Maskenauswahl](../ass_radar/relay/map_alignment.py)

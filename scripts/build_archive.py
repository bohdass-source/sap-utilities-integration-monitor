# ruff: noqa: E501 - the texts read better on one line
"""Write the fictional, de-identified incident archive that is used for text search only.

Every entry combines one of four causes per rule with one of two settings. Run from the project root:
``python3 scripts/build_archive.py`` (or with ``--check`` to compare the stored file).
"""

import argparse
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

TARGET = Path(__file__).resolve().parents[1] / "fixtures" / "archive" / "historical_incidents.json"

SWITCH = (
    "beim Lieferantenwechsel im Netzgebiet eines Verteilnetzbetreibers",
    "nach einem Umzug mit neuem Lieferbeginn",
)
IDENT = ("bei der Ermittlung für einen Neukunden", "bei der Ermittlung nach einem Eigentümerwechsel")
METER = ("bei monatlichen Werten eines Gewerbekunden", "bei Viertelstundenwerten einer Erzeugungsanlage")
MASTER = ("nach einer Adressänderung", "nach einer Änderung der Zuordnung zum Bilanzkreis")
LINK = ("an einer Schnittstelle zum Netzbetreiber", "an einer Schnittstelle zum Messstellenbetreiber")
LOG = ("beim Lesen des SAP-Protokolls", "beim Lesen eines Partnerportals")

# rule code: (title, settings, four pairs of cause and solution)
CASES: dict[str, tuple[str, tuple[str, str], list[tuple[str, str]]]] = {
    "MISSING_MALO_ID": ("MaLo-ID in der Folgeanfrage verloren", SWITCH, [
        ("Das Mapping übernahm die MaLo-ID nicht aus der Antwort, weil das Quellfeld umbenannt worden war.", "Feldzuordnung ergänzt, neue Fassung der Anmeldung geprüft und Bestätigung abgewartet."),
        ("Die Folgeanfrage startete, bevor die Antwort gespeichert war. Das Feld blieb leer.", "Startbedingung im Ablauf geändert. Die Anmeldung wartet jetzt auf die gespeicherte Antwort."),
        ("Eine Bereinigung entfernte führende Nullen und verwarf danach den Wert als ungültig.", "Datentyp der Zwischenablage auf Text gestellt und mit drei Testfällen bestätigt."),
        ("Ein Sonderweg für manuell angelegte Kunden kannte die Übernahme der MaLo-ID nicht.", "Sonderweg an den Standardablauf angeglichen und offene Fälle einzeln nachbearbeitet."),
    ]),
    "MALO_AMBIGUOUS": ("Mehrere mögliche Marktlokationen", IDENT, [
        ("In der Anfrage fehlte der Wohnungszusatz eines Mehrfamilienhauses.", "Zusatz beim Vertrieb erfragt und präzisierte Anfrage gestellt. Es blieb genau ein Treffer."),
        ("Bezug und Einspeisung derselben Anlage wurden als zwei Treffer gemeldet.", "Energierichtung in der Anfrage ergänzt und die Marktlokation für den Bezug übernommen."),
        ("Nach einer Zusammenlegung zweier Wohnungen waren beide Marktlokationen noch aktiv.", "Netzbetreiber legte die nicht mehr genutzte Marktlokation still und antwortete erneut."),
        ("Die Hausnummer wurde ohne Buchstabenzusatz übertragen.", "Zusatzfeld in der Kundenerfassung verpflichtend gemacht und Anfrage wiederholt gestellt."),
    ]),
    "MALO_NOT_FOUND": ("Keine Marktlokation zur Adresse", IDENT, [
        ("Die Anfrage ging an einen Netzbetreiber, der für das Netzgebiet nicht zuständig ist.", "Zuständigkeit anhand des Netzgebiets berichtigt und neuen Vorgang eröffnet."),
        ("Der Neubau war beim Netzbetreiber noch nicht angelegt.", "Fertigmeldung des Installateurs abgewartet und danach erfolgreich erneut angefragt."),
        ("Eine Straßenumbenennung war nur auf einer Seite erfasst.", "Alte Bezeichnung als Hinweis ergänzt. Der Netzbetreiber berichtigte seine Stammdaten."),
        ("Die Postleitzahl enthielt einen Zahlendreher aus dem Papiervertrag.", "Postleitzahl berichtigt und eine Prüfung gegen das Ortsverzeichnis eingeführt."),
    ]),
    "REPLY_UNMATCHED": ("Antwort ohne passenden Vorgang", IDENT, [
        ("Der Partner verwendete eine eigene Referenz statt der Referenz der Anfrage.", "Vorgang über die Nachrichten-ID belegt und manuell zugeordnet. Partner auf das Referenzfeld hingewiesen."),
        ("Zwei Anfragen nutzten versehentlich dieselbe Korrelationskennung.", "Vergabe der Kennung im Quellsystem berichtigt und die Antwort nach Rückfrage zugeordnet."),
        ("Die ursprüngliche Anfrage stammte aus einem abgelösten System.", "Vorgang aus der Übergabeliste nachgetragen und die Antwort mit Begründung zugeordnet."),
        ("Die Referenz wurde beim Partner nach zwanzig Zeichen abgeschnitten.", "Feldlänge mit dem Partner abgestimmt und betroffene Antworten einzeln belegt."),
    ]),
    "REPLY_MISSING_IDENT": ("Antwort zur MaLo-Anfrage blieb aus", IDENT, [
        ("Die Anfrage lag beim Netzbetreiber in einer manuellen Klärung.", "Bearbeitungsstand telefonisch erfragt. Die Antwort traf am selben Tag ein."),
        ("Der Netzbetreiber hatte geantwortet, die Antwort lag aber in den offenen Zuordnungen.", "Antwort zugeordnet und die abweichende Referenz mit dem Partner geklärt."),
        ("Eine Wartung beim Partner verzögerte alle Antworten.", "Wartungsende abgewartet und Eingang aller Antworten kontrolliert."),
        ("Die Anfrage wurde zugestellt, vom Fachsystem des Partners aber nicht übernommen.", "Partner übernahm die Nachricht nachträglich aus seinem Eingang."),
    ]),
    "REPLY_MISSING_SUPPLY_START": ("Bestätigung des Lieferbeginns fehlte", SWITCH, [
        ("Der Vorversorger hatte die Abmeldung noch nicht bestätigt.", "Klärung über den Netzbetreiber angestoßen und die Bestätigung am Folgetag erhalten."),
        ("Der Netzbetreiber prüfte ein bereits belegtes Datum manuell.", "Alternatives Datum mit dem Vertrieb abgestimmt und bestätigt bekommen."),
        ("Die Bestätigung kam über einen alten Verbindungsweg.", "Partner stellte auf den vereinbarten Weg um. Die Bestätigung wurde nachgeliefert."),
        ("Die Anmeldung war im Postfach des Partners als Dublette markiert.", "Partner prüfte die Fassung und antwortete auf die berichtigte Anmeldung."),
    ]),
    "REPLY_MISSING_MASTER_DATA": ("Antwort zur Stammdatenänderung fehlte", MASTER, [
        ("Der Empfänger verarbeitet Änderungen nur einmal nachts.", "Verarbeitungszeit dokumentiert und interne Frist mit dem Fachbereich neu bewertet."),
        ("Die Änderung wurde beim Empfänger wegen eines gesperrten Datensatzes zurückgestellt.", "Sperre beim Empfänger aufgehoben. Die Änderung wurde angenommen."),
        ("Dieselbe Änderung war bereits durch einen anderen Vorgang bestätigt.", "Doppelten Vorgang nach Vergleich der Stände begründet beendet."),
        ("Die Antwort wurde vom Empfänger an einen veralteten Ansprechpartner gesendet.", "Partnerdaten berichtigt und die Antwort erneut angefordert."),
    ]),
    "METER_DATA_MISSING": ("Erwartetes Messwertpaket fehlte", METER, [
        ("Das Kommunikationsmodul des Zählers war ohne Verbindung.", "Messstellenbetreiber las den Zähler vor Ort aus und lieferte die Werte nach."),
        ("Der Auftrag für die regelmäßige Lieferung war ausgelaufen.", "Auftrag verlängert und den fehlenden Zeitraum nachgefordert."),
        ("Die Lieferung enthielt einen falschen Zeitraum und wurde nicht zugeordnet.", "Zeitraum berichtigen lassen und die neue Lieferung verarbeitet."),
        ("Ein geplanter Zählerwechsel verschob die Lieferung um einen Tag.", "Wechseltermin im Vorgang vermerkt und Lieferung am Folgetag geprüft."),
    ]),
    "SUPPLY_START_REJECTED": ("Lieferbeginn vom Netzbetreiber abgelehnt", SWITCH, [
        ("Zum gewünschten Datum bestand noch ein laufender Vertrag des Vorversorgers.", "Lieferbeginn auf den ersten möglichen Tag verschoben und neu angemeldet."),
        ("Das gewünschte Datum lag außerhalb des zulässigen Zeitraums.", "Datum mit dem Vertrieb berichtigt. Die neue Anmeldung wurde bestätigt."),
        ("Name des Anschlussnutzers und Marktlokation passten nicht zusammen.", "Kundendaten geprüft, Schreibweise berichtigt und Anmeldung bestätigt bekommen."),
        ("Eine frühere Anmeldung für dieselbe Marktlokation war noch offen.", "Ältere Anmeldung zurückgenommen und die gültige Anmeldung bestätigen lassen."),
    ]),
    "MASTER_DATA_REJECTED": ("Stammdatenänderung zurückgewiesen", MASTER, [
        ("Der Absender war für das geänderte Feld nicht verantwortlich.", "Änderung über den verantwortlichen Marktpartner veranlasst."),
        ("Das Gültigkeitsdatum lag vor dem Beginn der Zuordnung.", "Datum berichtigt und die Änderung erneut eingereicht. Sie wurde angenommen."),
        ("Der neue Wert widersprach einem Pflichtfeld desselben Datensatzes.", "Beide Felder gemeinsam geändert und bestätigt bekommen."),
        ("Der Empfänger führte bereits einen neueren Stand.", "Eigenen Stand angeglichen und den Vorgang begründet beendet."),
    ]),
    "METER_PROCESSING_FAILED": ("Messwertverarbeitung mit Fehler beendet", METER, [
        ("Ein gesperrter Kundenvertrag verhinderte das Speichern der Werte.", "Sperre durch den Fachbereich aufgehoben und Paket im Zielsystem verarbeitet."),
        ("Das Paket war größer als die eingestellte Obergrenze.", "Lieferung in Monatspakete geteilt und Grenze dokumentiert."),
        ("Für den Zeitraum fehlte ein gültiges Zählwerk.", "Zählwerk nach Rücksprache ergänzt. Die Verarbeitung lief danach fehlerfrei."),
        ("Ein paralleler Abrechnungslauf hielt die Datensätze belegt.", "Laufzeiten entzerrt und das Paket nach dem Abrechnungslauf verarbeitet."),
    ]),
    "METER_DATA_CONFLICT": ("Zwei abweichende Messwertlieferungen", METER, [
        ("Eine Korrekturlieferung war nicht als Korrektur gekennzeichnet.", "Messstellenbetreiber bestätigte die zweite Fassung. Sie wurde als gültig übernommen."),
        ("Vorläufige und endgültige Werte wurden gleichzeitig geliefert.", "Endgültige Werte übernommen und Kennzeichnung mit dem Partner vereinbart."),
        ("Eine Lieferung verwendete Kilowatt, die andere Kilowattstunden.", "Einheit im Mapping berichtigt und beide Reihen erneut verglichen."),
        ("Zwei Portale lieferten dieselbe Messlokation mit verschobenen Zeitstempeln.", "Führendes Portal festgelegt und die zweite Lieferung abgestellt."),
    ]),
    "METER_DEVICE_UNKNOWN": ("Gerätenummer nicht bekannt", METER, [
        ("Ein Zählerwechsel war noch nicht im Zielsystem erfasst.", "Wechselmeldung nachgetragen und wartende Pakete verarbeitet."),
        ("Die Gerätenummer enthielt ein vorangestelltes Herstellerkürzel.", "Umsetzung des Kürzels ergänzt und mit fünf Geräten geprüft."),
        ("Das Gerät war einer falschen Messlokation zugeordnet.", "Zuordnung nach Bestätigung des Messstellenbetreibers berichtigt."),
        ("Ein Ersatzgerät wurde ohne Stammdaten eingebaut.", "Gerätestammdaten nachgefordert und Zuordnung bestätigt."),
    ]),
    "METER_PLAUSIBILITY_FAILED": ("Auffällige Messwerte", METER, [
        ("Der Wandlerfaktor war nach einem Umbau nicht angepasst.", "Faktor berichtigt und den Zeitraum neu geliefert bekommen."),
        ("Ein Leerstand senkte den Verbrauch unter die untere Grenze.", "Leerstand durch den Vertrieb bestätigt und Werte freigegeben."),
        ("Eine neue Wärmepumpe verdoppelte den Verbrauch.", "Kundenangabe bestätigt und Vergleichswert für die Prüfung angepasst."),
        ("Am Tag der Zeitumstellung wurde eine doppelte Stunde als Sprung gewertet.", "Zeitstempel mit Verschiebung zur Weltzeit übernommen und Reihe erneut geprüft."),
    ]),
    "MISSING_MELO_ID": ("Messwertpaket ohne MeLo-ID", METER, [
        ("Das Portal füllte die MeLo-ID nur bei neuen Verträgen.", "Portalbetreiber ergänzte das Feld und lieferte die Pakete erneut."),
        ("Die MeLo-ID stand in einem Kommentarfeld statt im Pflichtfeld.", "Zuordnung mit dem Absender berichtigt und die nächste Lieferung geprüft."),
        ("Bei virtuellen Messlokationen fehlte die Kennung in den Stammdaten.", "Kennung mit dem Netzbetreiber abgestimmt und hinterlegt."),
        ("Eine manuelle Nachlieferung enthielt nur die Zählernummer.", "Vollständige Lieferung angefordert und die unvollständige verworfen."),
    ]),
    "MAPPING_FIELD_INVALID": ("Ungültiges Feldformat im Mapping", MASTER, [
        ("Ein Datum wurde im Format Tag Monat Jahr statt als ISO-Datum übergeben.", "Umwandlung des Datums ergänzt und mit Grenzfällen geprüft."),
        ("Ein Dezimalkomma wurde als Tausendertrennzeichen gelesen.", "Zahlenformat im Mapping festgelegt und Werte erneut verglichen."),
        ("Eine Kennung verlor führende Nullen.", "Feld durchgehend als Text behandelt und Fehlerfälle nachbearbeitet."),
        ("Ein Freitext überschritt die zulässige Länge.", "Text im Quellsystem gekürzt und eine Längenprüfung vorgeschaltet."),
    ]),
    "MAPPING_CODE_UNKNOWN": ("Codewert ohne Umsetzung", MASTER, [
        ("Der Partner führte einen neuen Code vor dem vereinbarten Termin ein.", "Bedeutung schriftlich bestätigen lassen und Umsetzung ergänzt."),
        ("Ein Code für eine Sonderkundengruppe fehlte in der Tabelle.", "Eintrag nach fachlicher Freigabe hinzugefügt."),
        ("Groß- und Kleinschreibung des Codes wich ab.", "Vergleich vereinheitlicht und die Tabelle auf Dubletten geprüft."),
        ("Ein veralteter Code wurde aus einem Altsystem übernommen.", "Quelle auf den gültigen Code umgestellt und Bestand berichtigt."),
    ]),
    "COLLECT_UNAUTHORIZED": ("Lesezugriff auf Protokoll verweigert", LOG, [
        ("Das Kennwort des technischen Benutzers war abgelaufen.", "Zugangsdaten über den Geheimnisspeicher erneuert und Quelle vollständig nachgelesen."),
        ("Nach einer Rollenänderung fehlte die Leseberechtigung.", "Rolle durch die Berechtigungsverwaltung wiederhergestellt."),
        ("Der technische Benutzer war nach Fehlversuchen eines anderen Dienstes gesperrt.", "Benutzer entsperrt und jedem Dienst einen eigenen Zugang gegeben."),
        ("Die Quelle erlaubte nur noch bekannte Netzadressen.", "Adresse des Lesedienstes freigeben lassen und Zugriff bestätigt."),
    ]),
    "COLLECT_UNAVAILABLE": ("Protokollquelle nicht erreichbar", LOG, [
        ("Eine Wartung dauerte länger als angekündigt.", "Ende der Wartung abgewartet, erneut gelesen und auf Lücken geprüft."),
        ("Die Namensauflösung lieferte eine alte Adresse.", "Eintrag berichtigt. Danach waren alle Lesevorgänge erfolgreich."),
        ("Der Speicher des Quellsystems war voll.", "Betrieb schaffte Platz. Protokolle wurden ohne Lücke nachgelesen."),
        ("Ein Lastverteiler leitete Anfragen an einen abgeschalteten Server.", "Server aus der Verteilung genommen und Verfügbarkeit überwacht."),
    ]),
    "PARTNER_ENDPOINT_UNAVAILABLE": ("Partnersystem antwortete mit HTTP 503", LINK, [
        ("Der Partner hatte eine ungeplante Störung.", "Partner informiert. Zustellung lief nach der Behebung im Quellsystem weiter."),
        ("Eine Lastspitze am Monatsanfang überforderte das Partnersystem.", "Sendezeiten mit dem Partner entzerrt."),
        ("Ein Umzug auf eine neue Adresse war nicht mitgeteilt worden.", "Neue Adresse geprüft und Verbindung im Quellsystem umgestellt."),
        ("Der Partner aktualisierte seine Software während der Geschäftszeit.", "Wartungsfenster vereinbart und Zustellung bestätigt."),
    ]),
    "PARTNER_TIMEOUT": ("Übertragung ohne rechtzeitige Antwort", LINK, [
        ("Der Partner hatte die Nachricht trotz Zeitüberschreitung angenommen.", "Eingang bestätigen lassen und nicht erneut gesendet."),
        ("Sehr große Nachrichten überschritten die Wartezeit.", "Nachrichten aufgeteilt und Wartezeit gemeinsam angepasst."),
        ("Eine Prüfung beim Partner lief vor der Empfangsbestätigung.", "Partner bestätigt den Empfang jetzt vor der inhaltlichen Prüfung."),
        ("Ein Netzwerkgerät trennte lange Verbindungen vorzeitig.", "Einstellung durch den IT-Betrieb geändert und mit Testnachrichten bestätigt."),
    ]),
    "CERTIFICATE_EXPIRED": ("Verbindung wegen Zertifikat abgelehnt", LINK, [
        ("Die Erinnerung zur Erneuerung ging an ein stillgelegtes Postfach.", "Zertifikat erneuert und die Erinnerung auf ein Teampostfach umgestellt."),
        ("Das neue Zertifikat war hinterlegt, die Zwischenstelle fehlte in der Kette.", "Vollständige Kette installiert und Verbindung geprüft."),
        ("Der Partner hatte das neue Zertifikat noch nicht übernommen.", "Austauschtermin abgestimmt und erste Übertragung gemeinsam kontrolliert."),
        ("Eine falsche Systemzeit ließ ein gültiges Zertifikat abgelaufen erscheinen.", "Zeitabgleich des Servers wiederhergestellt."),
    ]),
    "EVENT_CONFLICT": ("Abweichender Inhalt bei gleicher Ereignis-ID", LOG, [
        ("Das Quellsystem überschrieb den Status, ohne eine neue ID zu vergeben.", "Quelle vergibt je Statuswechsel eine neue ID. Richtige Fassung nachgeliefert."),
        ("Test und Produktion schrieben in dasselbe Protokoll.", "Protokolle getrennt und die fremden Einträge ausgeschlossen."),
        ("Der Zähler für Ereignisse begann nach einem Neustart erneut bei eins.", "Startzeit in die Kennung aufgenommen."),
        ("Eine manuelle Korrektur änderte ein bereits geliefertes Ereignis.", "Korrekturen werden als eigenes Ereignis erfasst."),
    ]),
    "DUPLICATE_DELIVERY": ("Häufung identischer Zustellungen", LOG, [
        ("Die Quelle wiederholte Zustellungen wegen einer zu kurzen Wartezeit.", "Wartezeit erhöht. Die Zahl der Wiederholungen ging zurück."),
        ("Zwei geplante Aufgaben exportierten dasselbe Protokoll.", "Überflüssige Aufgabe abgeschaltet."),
        ("Nach einem Neustart wurde der letzte Tag erneut übertragen.", "Verhalten dokumentiert. Eine Bearbeitung war nicht nötig."),
        ("Ein Verbindungsabbruch verhinderte die Empfangsbestätigung.", "Verbindung stabilisiert und Zähler eine Woche beobachtet."),
    ]),
    "UNKNOWN_CAUSE": ("Fehlercode ohne Beschreibung", LINK, [
        ("Der Code stammte aus einer Eigenentwicklung und war nicht dokumentiert.", "Bedeutung mit der Entwicklung geklärt und dokumentiert."),
        ("Das Protokoll enthielt nur eine allgemeine Fehlermeldung.", "Ausführlichere Protokollierung eingeschaltet und Ursache beim nächsten Auftreten belegt."),
        ("Mehrere Folgefehler verdeckten den ersten Fehler.", "Verlauf rückwärts geprüft und den ersten Fehler einem gesperrten Datensatz zugeordnet."),
        ("Ein Partner meldete einen intern vergebenen Code.", "Übersetzungstabelle des Partners angefordert und den Fall aufgeklärt."),
    ]),
}  # fmt: skip


def build() -> list[dict[str, str]]:
    rng = random.Random(42)
    newest = datetime(2025, 12, 19, 14, tzinfo=timezone.utc)  # noqa: UP017 - runs on the system Python 3
    combinations = [
        (code, title, setting, cause, solution)
        for code, (title, settings, pairs) in CASES.items()
        for setting in settings
        for cause, solution in pairs
    ]
    rng.shuffle(combinations)
    entries = []
    for number, (code, title, setting, cause, solution) in enumerate(combinations, start=1):
        closed = newest - timedelta(hours=26 * (len(combinations) - number) + rng.randint(0, 9))
        entries.append(
            {
                "archive_key": f"ARC-2025-{number:03d}",
                "rule_code": code,
                "title": f"{title} {setting}",
                "summary": cause,
                "solution": solution,
                "closed_at": closed.isoformat(),
            }
        )
    return entries


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    entries = build()
    content = json.dumps(entries, ensure_ascii=False, indent=1) + "\n"
    if options.check:
        if TARGET.read_text(encoding="utf-8") != content:
            raise SystemExit(f"{TARGET} does not match this script")
    else:
        TARGET.parent.mkdir(parents=True, exist_ok=True)
        TARGET.write_text(content, encoding="utf-8")
    print(f"{len(entries)} entries, {len({e['rule_code'] for e in entries})} rule codes")


if __name__ == "__main__":
    main()

"""Fictional sources, interfaces and market partners."""

SOURCES = [
    {"source_id": "sim-lf-01", "name": "SAP IS-U (Simulation)", "system_kind": "SAP_ISU"},
    {"source_id": "sim-lf-02", "name": "SAP S/4HANA Utilities (Simulation)", "system_kind": "S4_UTILITIES"},
    {"source_id": "sim-cpi-01", "name": "Cloud-Integration-Protokoll (Simulation)", "system_kind": "CPI_SIM"},
    {"source_id": "sim-msb-02", "name": "MSB-Portal Süd (Simulation)", "system_kind": "MSB"},
    {"source_id": "sim-nb-01", "name": "NB-Portal Nord (Simulation)", "system_kind": "NB"},
    {"source_id": "sim-msb-01", "name": "MSB-Portal Nord (Simulation)", "system_kind": "MSB"},
    {"source_id": "sim-nb-02", "name": "NB-Portal West (Simulation)", "system_kind": "NB"},
]

_INTERFACES = [
    ("IF-LF-NB-01", "Lieferantenwechsel LF → NB", "sim-lf-01", "LF", "NB"),
    ("IF-LF-NB-02", "MaLo-Ermittlung LF → NB", "sim-lf-01", "LF", "NB"),
    ("IF-LF-NB-03", "Stammdaten LF → NB", "sim-lf-01", "LF", "NB"),
    ("IF-ERP-MW-01", "Messwertübernahme S/4HANA", "sim-lf-02", "MSB", "LF"),
    ("IF-ERP-MW-02", "Messwertprüfung S/4HANA", "sim-lf-02", "MSB", "LF"),
    ("IF-ERP-SD-01", "Stammdatenabgleich S/4HANA", "sim-lf-02", "LF", "NB"),
    ("IF-CPI-SD-01", "Stammdaten über Cloud Integration", "sim-cpi-01", "LF", "NB"),
    ("IF-CPI-LW-01", "Lieferantenwechsel über Cloud Integration", "sim-cpi-01", "LF", "NB"),
    ("IF-MSB-MW-02", "Messwerte MSB Süd", "sim-msb-02", "MSB", "LF"),
    ("IF-NB-LW-01", "Lieferantenwechsel NB Nord", "sim-nb-01", "LF", "NB"),
    ("IF-NB-ID-01", "MaLo-Ermittlung NB Nord", "sim-nb-01", "LF", "NB"),
    ("IF-MSB-MW-01", "Messwerte MSB Nord", "sim-msb-01", "MSB", "LF"),
    ("IF-MSB-SD-01", "Gerätestammdaten MSB Nord", "sim-msb-01", "LF", "MSB"),
    ("IF-NB-SD-02", "Stammdaten NB West", "sim-nb-02", "LF", "NB"),
    ("IF-NB-ID-02", "MaLo-Ermittlung NB West", "sim-nb-02", "LF", "NB"),
]
INTERFACES = [
    {"interface_id": k, "name": n, "source_id": s, "sender_role": a, "receiver_role": b}
    for k, n, s, a, b in _INTERFACES
]

# Who has to act on a finding, from the problem table of the functional specification.
OWNER_TEAMS = {
    "MISSING_MALO_ID": "Marktkommunikation",
    "MALO_AMBIGUOUS": "Marktkommunikation",
    "MALO_NOT_FOUND": "Marktkommunikation",
    "SUPPLY_START_REJECTED": "Marktkommunikation",
    "MASTER_DATA_REJECTED": "Marktkommunikation",
    "REPLY_MISSING_IDENT": "Prozessmanagement",
    "REPLY_MISSING_SUPPLY_START": "Prozessmanagement",
    "REPLY_MISSING_MASTER_DATA": "Prozessmanagement",
    "METER_DATA_MISSING": "Prozessmanagement",
    "METER_PROCESSING_FAILED": "Datenmanagement",
    "METER_DATA_CONFLICT": "Datenmanagement",
    "METER_DEVICE_UNKNOWN": "Datenmanagement",
    "METER_PLAUSIBILITY_FAILED": "Datenmanagement",
    "MISSING_MELO_ID": "Datenmanagement",
    "EVENT_CONFLICT": "Datenmanagement",
    "MAPPING_FIELD_INVALID": "Integrationsteam",
    "MAPPING_CODE_UNKNOWN": "Integrationsteam",
    "COLLECT_UNAVAILABLE": "Integrationsteam",
    "PARTNER_ENDPOINT_UNAVAILABLE": "Integrationsteam",
    "PARTNER_TIMEOUT": "Integrationsteam",
    "COLLECT_UNAUTHORIZED": "IT-Betrieb",
    "CERTIFICATE_EXPIRED": "IT-Betrieb",
    "UNKNOWN_CAUSE": "IT-Support",
}

_LF = [
    "Küstenstrom Demo",
    "Nordlicht Energie",
    "Elbwerk Vertrieb",
    "Dünenkraft",
    "Hansewind Strom",
    "Moorfeld Energie",
    "Backstein Strom",
    "Fördekraft",
    "Wattstrom Nord",
    "Inselnetz Vertrieb",
    "Alsterenergie",
    "Heidekraft",
    "Marschenstrom",
    "Leuchtfeuer Energie",
    "Seebrise Strom",
    "Kranichwerk",
    "Reetdach Energie",
    "Boddenkraft",
    "Sielstrom",
    "Ankerplatz Energie",
]
_NB = [
    "Netz Musterküste",
    "Netz Beispielmarsch",
    "Netz Probenhafen",
    "Netz Demoheide",
    "Netz Testförde",
    "Netz Musterdeich",
    "Netz Beispielbucht",
    "Netz Probenwald",
    "Netz Demoinsel",
    "Netz Testmoor",
]
_MSB = ["Messdienst Musterstadt", "Messdienst Beispielhafen", "Messdienst Probenau", "Messdienst Demotal"]

PARTNERS = [
    {"partner_id": f"{role}-{index:03d}", "name": f"{name} (fiktiv)", "role": role}
    for role, names in (("LF", _LF), ("NB", _NB), ("MSB", _MSB))
    for index, name in enumerate(names, start=1)
]

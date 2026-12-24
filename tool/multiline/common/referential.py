"""Reference lists: allowed values of the parameter workbooks and their codes.

Codes are used in output file names (e.g. the ReMetrica catfile
<year>_<entity>_<peril>_XX_<currency>_<zone>.csv).

The lists come from the R tool (PS6_multiline_main_eframe_Local.R, "Rewrite the
variables in the desired format"), with these changes:
  * entities: only the 12 entities kept by the migration decision of 2026-12-20, with
    three new codes: AXA Direct Japan DJP -> ADJ, AXA Direct Korea DRK -> ADK,
    AXA XL XLC -> XL;
  * perils: new list of 19 perils (decision of 2026-12-20); the R names
    "Health-PA-WC" and "Terror" stay accepted (Health HE, Terrorism TE);
  * zones: countries of the kept entities + WORLDWIDE + United States;
  * currencies: currencies of the kept entities + USD (AXA XL);
  * spelling of the displayed names (the R spellings stay accepted, see LEGACY_ALIASES);
  * entity, zone and currency are free: their lists are suggestions (FREE_PARAMETERS);
  * legal entity (US / NonUS / Other) removed, and the "Billions" amount unit removed.
"""

import re

ENTITIES = {
    "AXA Direct Japan": "ADJ",
    "AXA Direct Korea": "ADK",
    "AXA Belgium": "BEL",
    "AXA Switzerland": "CHE",
    "AXA Germany": "DEU",
    "AXA Spain": "ESP",
    "AXA France": "FRA",
    "AXA UK": "GBR",
    "AXA Ireland": "IRL",
    "AXA Italy": "ITA",
    "AXA Mexico": "MEX",
    "AXA XL": "XL",
}

PERILS = {
    "Marine": "MA",
    "Aviation": "AV",
    "Conflagration": "CF",
    "Conflagration Hazardous": "CFHZ",
    "Conflagration Urban": "CFUB",
    "Conflagration Non Hazardous": "CFNH",
    "Conflagration OPG": "CFOP",
    "Construction": "CO",
    "Health": "HE",
    "Nuclear": "NU",
    "Liability": "LB",
    "Cyber": "CB",
    "Terrorism": "TE",
    "Political Crisis and War": "PW",
    "Political Crisis and War Riot": "PWRI",
    "Political Crisis and War Aviation Terrorism": "PWAT",
    "Political Crisis and War War": "PWWA",
    "Political Crisis and War Sectoral Crisis": "PWSC",
    "Other": "OTH",
}

ZONES = {
    "WORLDWIDE": "WLD",
    "Belgium": "BEL",
    "France": "FRA",
    "Germany": "DEU",
    "Ireland": "IRL",
    "Italy": "ITA",
    "Japan": "JPN",
    "Korea (South)": "KOR",
    "Mexico": "MEX",
    "Spain": "ESP",
    "Switzerland": "CHE",
    "United Kingdom": "GBR",
    "United States": "USA",
}

CURRENCIES = {
    "CHF - Swiss Franc": "CHF",
    "EUR - Euro": "EUR",
    "GBP - Pound Sterling": "GBP",
    "JPY - Japanese Yen": "JPY",
    "KRW - South Korean Won": "KRW",
    "MXN - Mexican Peso": "MXN",
    "USD - US Dollar": "USD",
}

AMOUNT_UNITS = {"Units": "1", "Thousands": "K", "Millions": "M"}

# Names used by the R tool / legacy user_choice_parameters.xlsx -> current names.
LEGACY_ALIASES = {
    "peril": {"Health-PA-WC": "Health", "Terror": "Terrorism"},
    "currency": {
        "Switzerland Franc": "CHF - Swiss Franc",
        "Euro Member Countries": "EUR - Euro",
        "United Kingdom Pound": "GBP - Pound Sterling",
        "Japan Yen": "JPY - Japanese Yen",
        "Korea (South) Won": "KRW - South Korean Won",
        "Mexico Peso": "MXN - Mexican Peso",
        "United States Dollar": "USD - US Dollar",
    },
}

# Parameters whose list is only a suggestion: any value is accepted and, when it is not in
# the list, used as its own code (decision of 2026-12-20: the user is free to choose).
FREE_PARAMETERS = frozenset({"entity", "zone", "currency"})

# Parameter -> allowed names (dict name -> code)
REFERENTIAL = {
    "entity": ENTITIES,
    "peril": PERILS,
    "zone": ZONES,
    "currency": CURRENCIES,
    "amount_unit": AMOUNT_UNITS,
}


def canonical_name(parameter, value):
    """Return the current spelling of a value (legacy spellings and case/space variants accepted).

    Returns None when the value is not in the allowed list.
    """
    if value is None:
        return None
    text = " ".join(str(value).split())
    text = LEGACY_ALIASES.get(parameter, {}).get(text, text)
    allowed = REFERENTIAL[parameter]
    if text in allowed:
        return text
    lowered = {name.lower(): name for name in allowed}
    if text.lower() in lowered:
        return lowered[text.lower()]
    # Currency given as its bare ISO code ("EUR")
    if parameter == "currency":
        by_code = {code.lower(): name for name, code in allowed.items()}
        return by_code.get(text.lower())
    return None


def code_of(parameter, value):
    """Code of an allowed value (None if the value is not allowed)."""
    name = canonical_name(parameter, value)
    return None if name is None else REFERENTIAL[parameter][name]


def free_code(text):
    """Code of a free value (not in the list): the value without spaces and special characters."""
    return re.sub(r"[^A-Za-z0-9-]+", "", str(text))


def resolve_code(parameter, value):
    """Code of a parameter value: list code when the value is in the list, else free_code (free parameters)."""
    code = code_of(parameter, value)
    if code is None and parameter in FREE_PARAMETERS:
        code = free_code(value) or None
    return code

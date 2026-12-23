"""Generate the test input sets used to compare the R tool and the Python migration.

Each case is a folder of granularities (one per peril), laid out exactly like the
eFrame "01_inputs" folder expected by the R tool:

    <case>/<granularity>/Multiline_miss_factors.csv
    <case>/<granularity>/Multiline_severity_correlation_matrix.csv
    <case>/<granularity>/Multiline_loss_scenarios.csv + Distributions_LoB.csv   (scenario LoBs)
    <case>/<granularity>/Multiline_loss_custom.csv                              (custom LoBs)
    <case>/<granularity>/user_choice/user_choice_parameters.xlsx

Cases:
    multi_peril : 3 perils, 1 LoB each (single-LoB edge case, Poisson and NegBin)
    multi_lob   : 1 peril, 5 LoBs (all 4 distributions, mixed miss factors, 75% correlation)
    mixed       : 4 perils, 2 to 4 LoBs each (French/English csv, NegBin, 100% correlated
                  pair, custom severity peril)

Usage: python tests/data/generate_test_inputs.py
"""

import shutil
from pathlib import Path

import numpy as np
import openpyxl
from scipy import stats

HERE = Path(__file__).resolve().parent
OUT_DIR = HERE / "inputs"
# Template copied from the example inputs shipped with the R tool (keeps the layout of the sheet).
USER_CHOICE_TEMPLATE = HERE / "user_choice_parameters_template.xlsx"

FORMATS = {
    "French": {"label": "French (semicolon separator and comma decimal)", "sep": ";", "dec": ","},
    "English": {"label": "English (comma separator and dot decimal)", "sep": ",", "dec": "."},
}


def fmt_number(x, dec):
    s = repr(float(x)) if not float(x).is_integer() else str(int(x))
    return s.replace(".", dec)


def write_table(path, header, rows, fmt):
    sep, dec = FORMATS[fmt]["sep"], FORMATS[fmt]["dec"]
    lines = [sep.join(header)]
    for row in rows:
        lines.append(sep.join(v if isinstance(v, str) else fmt_number(v, dec) for v in row))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_user_choice(path, params):
    path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(USER_CHOICE_TEMPLATE, path)
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[0]
    for row in ws.iter_rows(min_row=2, max_col=2):
        name = row[0].value
        if name in params:
            row[1].value = params[name]
    wb.save(path)


def write_granularity(case_dir, gran):
    """gran: dict with name, fmt, user_choice overrides, lobs (list of dicts), correlation."""
    gdir = case_dir / gran["name"]
    gdir.mkdir(parents=True, exist_ok=True)
    fmt = gran["fmt"]
    lobs = gran["lobs"]
    names = [l["name"] for l in lobs]

    write_table(gdir / "Multiline_miss_factors.csv", ["LoBName", "MissFactor"],
                [[l["name"], l["miss_factor"]] for l in lobs], fmt)

    corr = np.asarray(gran["correlation"], dtype=float)
    write_table(gdir / "Multiline_severity_correlation_matrix.csv", [""] + names,
                [[n] + list(corr[i]) for i, n in enumerate(names)], fmt)

    scen = [l for l in lobs if "custom" not in l]
    if scen:
        write_table(gdir / "Multiline_loss_scenarios.csv",
                    ["LoBName", "Threshold", "RP1", "Loss_RP1", "RP2", "Loss_RP2", "Limit"],
                    [[l["name"], l["threshold"], l["rp1"], l["loss_rp1"], l["rp2"], l["loss_rp2"], l["limit"]]
                     for l in scen], fmt)
        write_table(gdir / "Distributions_LoB.csv", ["LoBName", "Distribution"],
                    [[l["name"], l["distribution"]] for l in scen], fmt)

    custom = [l for l in lobs if "custom" in l]
    if custom:
        pct = np.round(np.linspace(0, 1, 1001), 3)
        cols = [l["custom"](pct) for l in custom]
        write_table(gdir / "Multiline_loss_custom.csv", ["Percentile"] + [l["name"] for l in custom],
                    [[p] + [round(float(c[i]), 2) for c in cols] for i, p in enumerate(pct)], fmt)

    base = {
        "Input.format": FORMATS[fmt]["label"],
        "Output.format": FORMATS[fmt]["label"],
        "DateFormat": "dd/mm/YYYY - Europe",
        "Target.year": 2027,
        "AoC_bool": "No",
        "simulation_size": 1000000,
        "simulation_catfile": 50000,
        "EventIDMin": 1,
        "EventIDMax": 1000000,
        "full_graphical_analysis": "Yes",
        "pre_unit": "Units",
        "SubEntity": "NonUS",
    }
    base.update(gran["user_choice"])
    write_user_choice(gdir / "user_choice" / "user_choice_parameters.xlsx", base)


def corr_matrix(n, rho, overrides=()):
    m = np.full((n, n), rho)
    np.fill_diagonal(m, 1.0)
    for i, j, v in overrides:
        m[i, j] = m[j, i] = v
    return m


def lob(name, dist, threshold, rp1, loss1, rp2, loss2, limit, mf=0.0):
    return {"name": name, "distribution": dist, "threshold": threshold, "rp1": rp1, "loss_rp1": loss1,
            "rp2": rp2, "loss_rp2": loss2, "limit": limit, "miss_factor": mf}


def lognormal_custom(threshold, meanlog, sdlog, limit):
    def q(p):
        p = np.clip(p, 0, 0.9999)
        return np.minimum(threshold + stats.lognorm.ppf(p, s=sdlog, scale=np.exp(meanlog)), limit)
    return q


# Return periods must exceed 1 / (frequency_mean * (1 - miss_factor)), otherwise the
# scenario point lies below the frequency of the LoB and cannot be fitted.
CASES = {
    "multi_peril": [
        {"name": "Aviation", "fmt": "French",
         "user_choice": {"Entity.name": "AXA France", "MM_name": "Aviation", "Zone": "France",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.05, "frequency_var": 0.05},
         "lobs": [lob("Aviation_Hull", "Lognormale", 1e6, 50, 5e6, 250, 2.5e7, 1.5e8)],
         "correlation": [[1]]},
        {"name": "Marine", "fmt": "French",
         "user_choice": {"Entity.name": "AXA France", "MM_name": "Marine", "Zone": "France",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.08, "frequency_var": 0.12},
         "lobs": [lob("Marine_Cargo", "Weibull", 5e5, 25, 3e6, 200, 1.2e7, 8e7)],
         "correlation": [[1]]},
        {"name": "Health-PA-WC", "fmt": "French",
         "user_choice": {"Entity.name": "AXA France", "MM_name": "Health-PA-WC", "Zone": "France",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.04, "frequency_var": 0.04},
         "lobs": [lob("Health_Personal", "Generalized Pareto", 5e5, 30, 2e6, 200, 1.4e7, 6e7)],
         "correlation": [[1]]},
    ],
    "multi_lob": [
        {"name": "Construction", "fmt": "French",
         "user_choice": {"Entity.name": "AXA Germany", "MM_name": "Construction", "Zone": "Germany",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.05, "frequency_var": 0.05},
         "lobs": [
             lob("Property_Commercial", "Lognormale", 1e6, 50, 8e6, 250, 4e7, 2e8, 0.0),
             lob("Engineering_CAR", "Weibull", 1e6, 50, 1e7, 250, 3.5e7, 1.5e8, 0.0),
             lob("Liability_General", "Generalized Pareto", 5e5, 50, 3e6, 250, 1.5e7, 1e8, 0.5),
             lob("WorkersComp", "Pareto Right Truncated", 2e5, 50, 1e6, 250, 4e6, 3e7, 0.5),
             lob("Liability_Professional", "Lognormale", 5e5, 50, 2e6, 250, 9e6, 5e7, 0.25),
         ],
         "correlation": corr_matrix(5, 0.75)},
    ],
    "mixed": [
        {"name": "Aviation", "fmt": "French",
         "user_choice": {"Entity.name": "AXA Belgium", "MM_name": "Aviation", "Zone": "Belgium",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.05, "frequency_var": 0.05},
         "lobs": [
             lob("Aviation_Hull", "Lognormale", 1e6, 50, 6e6, 250, 3e7, 1.5e8, 0.0),
             lob("Aviation_Liability", "Generalized Pareto", 1e6, 50, 4e6, 250, 2.5e7, 2e8, 0.0),
             lob("Property_Ground", "Weibull", 5e5, 50, 2e6, 250, 8e6, 4e7, 0.5),
         ],
         "correlation": corr_matrix(3, 0.75, [(0, 1, 0.9)])},
        {"name": "Marine", "fmt": "English",
         "user_choice": {"Entity.name": "AXA UK", "MM_name": "Marine", "Zone": "United Kingdom",
                         "Currency": "United Kingdom Pound", "frequency_mean": 0.08, "frequency_var": 0.16},
         "lobs": [
             lob("Marine_Hull", "Lognormale", 5e5, 25, 4e6, 200, 1.8e7, 1e8, 0.0),
             lob("Marine_Cargo", "Weibull", 5e5, 25, 2e6, 200, 9e6, 6e7, 0.0),
             lob("Marine_PI", "Pareto Right Truncated", 2e5, 50, 1.5e6, 200, 5e6, 4e7, 0.5),
             lob("Energy_Offshore", "Generalized Pareto", 1e6, 50, 5e6, 200, 3e7, 2.5e8, 0.25),
         ],
         "correlation": corr_matrix(4, 0.5)},
        # Two LoBs fully correlated: exercises the reduction of the correlation matrix
        # before the Cholesky decomposition.
        {"name": "Health-PA-WC", "fmt": "French",
         "user_choice": {"Entity.name": "AXA Belgium", "MM_name": "Health-PA-WC", "Zone": "Belgium",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.04, "frequency_var": 0.04},
         "lobs": [
             lob("Health_Personal", "Lognormale", 5e5, 30, 2.5e6, 200, 1.3e7, 6e7, 0.0),
             lob("Health_Commercial", "Lognormale", 5e5, 30, 1.5e6, 200, 7e6, 8e7, 0.0),
             lob("WorkersComp", "Weibull", 2e5, 75, 1e6, 200, 5e6, 3e7, 0.5),
         ],
         "correlation": corr_matrix(3, 0.75, [(0, 1, 1.0)])},
        # Custom severities (percentile tables) instead of scenarios.
        {"name": "Construction", "fmt": "French",
         "user_choice": {"Entity.name": "AXA Belgium", "MM_name": "Construction", "Zone": "Belgium",
                         "Currency": "Euro Member Countries", "frequency_mean": 0.03, "frequency_var": 0.03},
         "lobs": [
             {"name": "Engineering_CAR", "miss_factor": 0.0,
              "custom": lognormal_custom(1e6, np.log(3e6), 1.0, 1.2e8)},
             {"name": "Liability_General", "miss_factor": 0.5,
              "custom": lognormal_custom(5e5, np.log(1e6), 1.2, 6e7)},
         ],
         "correlation": corr_matrix(2, 0.75)},
    ],
}


def main():
    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    for case, grans in CASES.items():
        for gran in grans:
            write_granularity(OUT_DIR / case, gran)
        print(f"{case}: {', '.join(g['name'] for g in grans)}")
    print(f"Written to {OUT_DIR}")


if __name__ == "__main__":
    main()

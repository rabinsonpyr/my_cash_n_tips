"""Turns the monthly Excel sheets into one clean table for one person."""
import re
from datetime import date

import pandas as pd

MONTHS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "maj": 5, "may": 5, "jun": 6, "jul": 7,
          "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dec": 12}
WEEKDAYS = {"mon": 0, "man": 0, "tue": 1, "tir": 1, "wed": 2, "ons": 2, "thu": 3, "tor": 3,
            "fri": 4, "fre": 4, "sat": 5, "lor": 5, "lør": 5, "sun": 6, "son": 6, "søn": 6}


def _key(value):
    return re.sub(r"\s+", "", str(value)).upper()


def _to_date(month_text, day, weekday_text, this_year):
    month = MONTHS.get(str(month_text).strip().lower()[:3])
    if month is None or pd.isna(day):
        return None
    weekday = WEEKDAYS.get(str(weekday_text).strip().lower()[:3])
    day = int(day)
    # The sheet has no year, so use the weekday to find which year fits.
    for year in (this_year, this_year - 1, this_year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if weekday is None or candidate.weekday() == weekday:
            return candidate
    try:
        return date(this_year, month, day)
    except ValueError:
        return None


def parse_workbook(sheets, my_name, this_year):
    """sheets: dict of sheet name -> DataFrame read with header=None."""
    my_key = _key(my_name)
    frames, found_name = [], False

    for sheet_name, raw in sheets.items():
        raw = raw.reset_index(drop=True)
        header_row = next(
            (i for i in range(min(len(raw), 20)) if (raw.iloc[i].map(_key) == "DATO").any()), None
        )
        if header_row is None:
            continue
        heads = raw.iloc[header_row].map(_key)
        by_name = {name: idx for idx, name in heads.items() if name not in ("", "NAN")}
        dato = by_name["DATO"]
        body = raw.iloc[header_row + 1:]
        nan = pd.Series(float("nan"), index=body.index)

        def numeric(name):
            return pd.to_numeric(body[by_name[name]], errors="coerce") if name in by_name else nan

        found_name = found_name or my_key in by_name
        tips = numeric(my_key)
        cih = numeric("CIH")
        person = body[by_name["PERSON"]].map(_key) if "PERSON" in by_name else nan.map(_key)

        months = body[dato - 1].ffill() if dato >= 1 else nan
        weekdays = body[dato + 1] if (dato + 1) in body.columns else nan
        days = pd.to_numeric(body[dato], errors="coerce")
        dates = [_to_date(m, d, w, this_year) for m, d, w in zip(months, days, weekdays)]

        frame = pd.DataFrame({
            "work_date": dates,
            "tips": tips.values,
            "cih": cih.values,
            "holder": (person == my_key).values,
            "sheet": str(sheet_name),
        })
        frames.append(frame.dropna(subset=["work_date"]))

    if not frames:
        raise ValueError("No sheet with a DATO header row was found in the file.")
    if not found_name:
        raise ValueError(f"No column named '{my_name}' was found in the header row.")

    df = pd.concat(frames, ignore_index=True)
    df["tips"] = df["tips"].fillna(0.0)
    df["holder"] = df["holder"].astype(bool)
    return df.sort_values("work_date").reset_index(drop=True)

from datetime import date

# Norwegian public holidays, 2025-12 to 2027-05.
# shortcut: fixed list, extend before predicting or training past 2027-05-31.
HOLIDAYS = [
    date(2025, 12, 25),
    date(2025, 12, 26),
    date(2026, 1, 1),
    date(2026, 4, 2),  # Maundy Thursday
    date(2026, 4, 3),  # Good Friday
    date(2026, 4, 5),  # Easter Sunday
    date(2026, 4, 6),  # Easter Monday
    date(2026, 5, 1),
    date(2026, 5, 14),  # Ascension Day
    date(2026, 5, 17),
    date(2026, 5, 24),  # Whit Sunday
    date(2026, 5, 25),  # Whit Monday
    date(2026, 12, 25),
    date(2026, 12, 26),
    date(2027, 1, 1),
    date(2027, 3, 25),  # Maundy Thursday
    date(2027, 3, 26),  # Good Friday
    date(2027, 3, 28),  # Easter Sunday
    date(2027, 3, 29),  # Easter Monday
    date(2027, 5, 1),
    date(2027, 5, 6),  # Ascension Day
    date(2027, 5, 16),  # Whit Sunday
    date(2027, 5, 17),  # also Whit Monday
]

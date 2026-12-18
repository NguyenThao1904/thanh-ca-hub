"""Weekly PowerPoint decks: song lyrics stored in the database, rendered with a template.

- content.py: what goes into a deck (songs with their slides, Đáp ca, Alleluia).
- templates/: the look and order of each deck ("Thứ 5" and "CN"), as configuration.
- liturgy.py: the week of the liturgical year (week, year, season) for file names and titles.
- fit.py: font sizes and slide splitting.
- render.py: the engine that writes the .pptx, shared by every template.
- legacy.py: reads lyrics out of the choir's old one-song decks (one-time import).
"""

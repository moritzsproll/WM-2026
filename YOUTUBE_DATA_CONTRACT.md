# Übergabevertrag für das YouTube-Team

## Eingabe

Als Match-Liste dient `data/exports/match_catalog.csv`. Die `match_id` wird
unverändert übernommen.

## Videos

Vorlage: `contracts/youtube_videos_template.csv`

Pro Match werden genau drei eindeutig zugeordnete Videos geliefert. Die Spalte
`selection_rank` enthält genau die Werte 1, 2 und 3.

Pflichtfelder:

```text
video_id
match_id
video_title
channel_name
published_at
video_url
search_query
selection_rank
```

Ein Video darf sich nur auf ein konkretes WM-Spiel beziehen. Sammelvideos zu
mehreren Spielen werden nicht aufgenommen.

## Kommentare

Vorlage: `contracts/youtube_comments_template.csv`

Pflichtfelder:

```text
comment_id
video_id
text_original
published_at
updated_at
author_name
like_count
reply_count
```

Jede `video_id` der Kommentare muss in der gleichzeitig gelieferten
Videodatei vorkommen. IDs müssen eindeutig, Texte nicht leer, Zeitstempel
ISO-formatiert und Zähler nichtnegativ sein.

## Rückgabe

```text
data/raw/youtube/youtube_videos.csv
data/raw/youtube/youtube_comments.csv
```

Das Notebook `03_integration.ipynb` validiert beide Dateien, speichert die
Originalfelder in den YouTube-Stagingtabellen und überführt gültige Kommentare
in das gemeinsame `reactions`-Schema.

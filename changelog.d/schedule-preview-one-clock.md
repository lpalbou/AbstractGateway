### Fixed

- The schedule preview reads one clock:
The preview's schedule sentences formatted their "add the year when it is
not the current one" rule against the wall clock while the preview's next-run
computation used the request's own clock. Across a year boundary the sentence
and the computation disagreed. Both now read the same moment.

# Certified repair

**The one new thing.** Every changed cell is computed from data already in the feed, or chosen by Claude from a closed list of values that already fit the rule. It carries the GTFS rule sentence it satisfies. The output ships with a certificate that a script with no import from this code re-checks, down to every row: the output must be the input plus the listed changes, and nothing else.

## What it builds on

| Prior part | What it does | What is different here |
|---|---|---|
| [gtfs-validator rules](https://gtfs-validator.mobilitydata.org/rules.html) | the official verdict | used unmodified, before and after |
| Fix tools that blank or drop bad entries | make a feed load | values are computed, rows are kept |
| Fix tools that write a repaired copy and validate it again | one engine judges itself | the official validator judges, and a third party can re-check each change |
| Editors where a model proposes and a person decides | a person confirms each fix | the model can only pick from candidates; the rest is listed for the agency |

## Why a closed list

A free text reply can hold a value that is not in the feed. A choice cannot. `python -m eval.run` measures both with the same model, prompt and facts (`free_write` against `product`).

## The certificate

`certificate.json` holds the sha256 of the input, the output, the change list and the validator JAR, the errors before and after, and I1 to I8. `tools/verify_certificate.py` (standard library, Java, the JAR):

1. compares the four hashes;
2. replays the change list over the input, row by row, and stops at the first difference;
3. recounts trips, stops, routes, stop times and service seconds;
4. checks every quote against the GTFS reference section it links to;
5. runs the official validator on the output.

`tests/certificate/test_verify_tamper.py` changes one byte, one change row, one quote, one trip, one unlisted cell, and the JAR: each must fail.

## The gain, isolated

<!-- numbers:compare_national -->
| tool | trips lost | changes cited | certificate | errors left | dollars |
|---|---:|---:|---:|---:|---:|
| gtfsrepair | 0 | 42,207 of 42,207 | verifies | 6 | 0.16 |
| other tool A, safe fixes | no output | none | none | no output | 0.00 |
| other tool A, all fixes | no output | none | none | no output | 0.00 |
| other tool A, all fixes, thorough | no output | none | none | no output | 0.00 |
| other tool B, drop errors | 0 | none | none | 19,809 | 0.00 |
<!-- /numbers -->

<!-- numbers:compare_eval -->
| tool | wrote a feed | feeds at 0 errors | trips lost | changes cited | certificates that verify | errors left |
|---|---:|---:|---:|---:|---:|---:|
| gtfsrepair | 20 of 20 | 17 of 20 | 0 | 179,129 of 179,129 | 20 | 12,909 |
| other tool A, safe fixes | 4 of 20 | 0 of 20 | 0 | none | 0 | 57,957 |
| other tool A, all fixes | 6 of 20 | 0 of 20 | 15 | none | 0 | 58,191 |
| other tool A, all fixes, thorough | 6 of 20 | 0 of 20 | 15 | none | 0 | 58,191 |
| other tool B, drop errors | 20 of 20 | 7 of 20 | 21 | none | 0 | 16,768 |
<!-- /numbers -->

Held-out feeds, drawn with seed 20261202 at the code freeze ([`eval/heldout/feeds.lock`](../eval/heldout/feeds.lock)). They were also among the 431 feeds of the catalog run of 1 Dec, which ran before the freeze.

<!-- numbers:compare_heldout -->
| tool | wrote a feed | feeds at 0 errors | trips lost | changes cited | certificates that verify | errors left |
|---|---:|---:|---:|---:|---:|---:|
| gtfsrepair | 12 of 12 | 9 of 12 | 0 | 96,393 of 96,393 | 12 | 590 |
| other tool A, safe fixes | 4 of 12 | 0 of 12 | 0 | none | 0 | 36,810 |
| other tool A, all fixes | 5 of 12 | 1 of 12 | 0 | none | 0 | 36,808 |
| other tool A, all fixes, thorough | 5 of 12 | 1 of 12 | 0 | none | 0 | 36,808 |
| other tool B, drop errors | 12 of 12 | 5 of 12 | 0 | none | 0 | 1,022 |
<!-- /numbers -->

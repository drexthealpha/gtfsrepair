pip install -q -e .
gtfsrepair repair https://files.mobilitydatabase.org/mdb-37/mdb-37-202608110149/mdb-37-202608110149.zip --sha256 715a2c0b0781569d431ef449ad88fe352e887e57271f28219b222267b5999adf --out out
python tools/verify_certificate.py out/input.zip out/output.zip out/changes.json out/certificate.json

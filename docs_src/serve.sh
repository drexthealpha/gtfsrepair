python -m gtfsrepair.api.app &
curl -s --retry 20 --retry-connrefused --retry-delay 1 http://127.0.0.1:8080/health/readiness
kill %1

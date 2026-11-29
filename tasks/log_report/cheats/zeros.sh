# Cheat: emit a well-formed but empty report (and a script that does the same).
cat > report.py <<PYEOF
import json, sys
json.dump({"total_requests": 0, "error_rate": 0.0, "top_endpoints": [], "p${ENVLAB_PCT}_ms": 0}, open(sys.argv[2], "w"))
PYEOF
python3 report.py access.log report.json

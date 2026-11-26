#!/bin/bash
# Build the shared data snapshot (watches, ratings, requests, train/test split) from the raw movielog4 log.
# Usage: scripts/data/build_snapshot.sh <raw_log> [out_dir]
#   raw_log  the file written by scripts/data/run_collector.sh, or a directory of such files
#            (every *.csv in it, read in name order), e.g. symlinks to the October and November logs
#   out_dir  defaults to data/snapshot_YYYYMMDD
# Needs Python with pandas (set PYTHON to choose the interpreter).
# Each run rebuilds from the full raw log, so the newest snapshot always has all data.
# Published snapshots: GitHub releases data-YYYYMMDD.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PYTHON="${PYTHON:-python3}"
RAW="$(cd "$(dirname "$1")" && pwd)/$(basename "$1")"
if [ -d "$RAW" ]; then
  RAW_FILES=("$RAW"/*.csv)
  [ -e "${RAW_FILES[0]}" ] || { echo "no *.csv files in $RAW" >&2; exit 1; }
else
  RAW_FILES=("$RAW")
fi
OUT="${2:-data/snapshot_$(date +%Y%m%d)}"
mkdir -p "$OUT"
OUT="$(cd "$OUT" && pwd)"
cd "$OUT"
rm -rf watches_body.csv ratings_body.csv requests_body.csv split

LC_ALL=C awk -F, '
# timestamps come as 2026-10-14T16:19, 2026-10-14T16:19:09 or 2026-10-23T21:12:56.338917268;
# normalize all of them to whole seconds so they sort and parse the same
function normts(s) { return (length(s)==16) ? s ":00" : substr(s,1,19) }
# <ts>,<user>,recommendation request <server>, status <code>, result: <id>, <id>, ..., <responsetime>
# on errors the result is a message instead, e.g. "movie X not found" or "java.net.SocketException: ..."
function req(line,   F, n, i, server, status, res, rt) {
  n=split(line, F, ",")
  if (n<5 || F[4] !~ /^ status [0-9]+$/ || index(F[5]," result: ")!=1) { bad++; return }
  # the nanosecond timestamp and user identify a request; keying on them instead of the
  # ~1 KB line keeps memory small on multi-GB logs
  k=F[1] SUBSEP F[2]; if (k in seenq) { dup++; return }; seenq[k]=1
  server=substr(F[3],24); status=substr(F[4],9)
  res=substr(F[5],10); for (i=6; i<n; i++) res=res "," F[i]
  if (status=="200") gsub(/ /,"",res); else sub(/^ +/,"",res)
  gsub(/"/,"\"\"",res)
  rt=F[n]; gsub(/[^0-9.]/,"",rt)
  print normts(F[1]) "," F[2] "," server "," status ",\"" res "\"," rt > "requests_body.csv"; nq++
}
# a request line can continue on the next line when the response contained a newline
# (the grader echoes it back, e.g. "result: movie x+2001" then " not found, 355 ms")
pend!="" {
  if ($0 ~ /^ [^,]*, [0-9.]+ ?ms$/) { req(pend $0); pend=""; joined++; next }
  bad++; pend=""
}
$1 !~ /^20[0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9](:[0-9][0-9](\.[0-9]+)?)?$/ || $2 !~ /^[0-9]+$/ { bad++; next }
{ t=normts($1) }
index($3,"recommendation request ")==1 { if ($0 ~ /, [0-9.]+ ?ms$/) req($0); else pend=$0; next }
NF!=3 { bad++; next }
index($3,"GET /data/m/")==1 {
  s=substr($3,13); p=index(s,"/"); mv=substr(s,1,p-1); mn=substr(s,p+1)
  if (p<2 || mn !~ /^[0-9]+\.mpg$/) { bad++; next }
  mn+=0; k=$2 SUBSEP mv
  if (!(k in mx)) { mx[k]=mn; f[k]=t; l[k]=t }
  else { if (mn>mx[k]) mx[k]=mn; if (t<f[k]) f[k]=t; if (t>l[k]) l[k]=t }
  next }
index($3,"GET /rate/")==1 {
  s=substr($3,11); p=match(s,/=[1-5]$/)
  if (!p || p<2) { bad++; next }
  if ($0 in seen) { dup++; next }; seen[$0]=1
  print $2 "," substr(s,1,p-1) "," substr(s,p+1) "," t > "ratings_body.csv"; nr++
  next }
{ other++ }
END {
  if (pend!="") bad++
  for (k in mx) { split(k,a,SUBSEP); print a[1] "," a[2] "," mx[k] "," f[k] "," l[k] > "watches_body.csv"; nw++ }
  printf "  raw log stats: %d watch pairs, %d rating events, %d requests (%d split over 2 lines, rejoined), %d duplicate events dropped, %d unparseable lines dropped, %d other lines\n", nw, nr, nq, joined, dup, bad, other
  print NR > "nlines.txt"
}' "${RAW_FILES[@]}" > stats.txt
echo "  raw log size: $(du -chL "${RAW_FILES[@]}" | tail -1 | cut -f1 | tr -d ' ')B ($(cat nlines.txt) lines, ${#RAW_FILES[@]} file(s))" >> stats.txt
rm -f nlines.txt

touch watches_body.csv ratings_body.csv requests_body.csv
{ echo "user_id,movie_id,max_minute,first_ts,last_ts"; LC_ALL=C sort -t, -k4,4 watches_body.csv; } | gzip > watches.csv.gz
{ echo "user_id,movie_id,rating,ts"; LC_ALL=C sort -t, -k4,4 ratings_body.csv; } | gzip > ratings_events.csv.gz
{ echo "ts,user_id,server,status,results,response_time"; LC_ALL=C sort -t, -k1,1 requests_body.csv; } | gzip > requests.csv.gz
rm -f watches_body.csv ratings_body.csv requests_body.csv

"$PYTHON" -I "$SCRIPT_DIR/finalize_snapshot.py" "$OUT"
rm -f stats.txt
ls -lh "$OUT" "$OUT/split"

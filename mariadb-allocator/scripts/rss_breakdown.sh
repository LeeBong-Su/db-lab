#!/bin/bash
# rss_breakdown.sh — mariadbd RSS를 영역별로 나눠 합산 (/proc/PID/smaps 읽기만 함)
#  - [heap]        : 할당자가 sbrk로 늘린 힙 (tcmalloc 비디버그 빌드는 sbrk 우선) → SQL/세션/InnoDB ut_malloc + 할당자 보유분
#  - dd(DONTDUMP)  : InnoDB 버퍼풀 chunk + redo log 버퍼 (allocate_large_dontdump → MADV_DONTDUMP)
#  - 기타 익명     : 할당자 mmap 확장분(jemalloc은 대부분 여기), 스레드 스택, key cache/Aria pagecache 등
#  - 파일 매핑     : 바이너리/라이브러리/공유 매핑
# 사용법: ./rss_breakdown.sh [PID]   (기본: pidof mariadbd)
PID=${1:-$(pidof mariadbd)}
[ -r /proc/$PID/smaps ] || { echo "smaps를 읽을 수 없음 (PID=$PID, root 필요)"; exit 1; }

awk '
  # VMA 헤더: 주소범위 권한 offset dev inode [이름]
  /^[0-9a-f]+-[0-9a-f]+ / { name=$6; rss=0; ahp=0; next }
  /^Rss:/           { rss=$2; next }
  /^AnonHugePages:/ { ahp=$2; next }
  # VmFlags는 VMA 블록의 마지막 줄 → 여기서 분류
  /^VmFlags:/ {
    dd = ($0 ~ / dd( |$)/)
    if (name == "[heap]")                            b="heap"
    else if (name == "" && dd)                       b="dd"
    else if (name == "" || name ~ /^\[(stack|anon)/) b="anon"
    else                                             b="file"
    R[b]+=rss; H[b]+=ahp; N[b]++
  }
  END {
    split("heap dd anon file", order, " ")
    label["heap"]="[heap] (할당자 sbrk 힙)"
    label["dd"]="DONTDUMP 익명 (버퍼풀+로그버퍼)"
    label["anon"]="기타 익명 (mmap 힙/스택/키캐시)"
    label["file"]="파일 매핑"
    printf "%-34s %6s %10s %14s\n", "영역", "VMA수", "RSS(GiB)", "AnonHuge(GiB)"
    for (i=1;i<=4;i++){ k=order[i]; t+=R[k]
      printf "%-34s %6d %10.2f %14.2f\n", label[k], N[k], R[k]/1048576, H[k]/1048576 }
    printf "%-34s %6s %10.2f\n", "합계", "", t/1048576
  }' /proc/$PID/smaps

echo
echo "THP enabled      : $(cat /sys/kernel/mm/transparent_hugepage/enabled 2>/dev/null)"
echo "THP max_ptes_none: $(cat /sys/kernel/mm/transparent_hugepage/khugepaged/max_ptes_none 2>/dev/null)"
echo "LD_PRELOAD(환경) : $(tr '\0' '\n' < /proc/$PID/environ 2>/dev/null | grep -E '^(LD_PRELOAD|TCMALLOC_|MALLOC_CONF)' | tr '\n' ' ')"

#!/system/bin/sh
# 一键批量翻译简介：自动找容器 -> 同步脚本 -> 按需启动模型 -> 翻译 -> 关闭模型 -> 导出报告
# 参数原样传给 batch_overview.py： --sample 1 / --apply / --apply --limit 5 / --retry-failed
#                              --only-ids @/sdcard/jf_ids.txt（第 8 轮新增）

# ★ 第 14 轮：Jellyfin 地址 / token / 库 ID / 标题开关由电脑侧写进 /sdcard/jf_env.sh。
#   手机模式下脚本拿不到电脑的环境变量，又没有内置 token（第 12 轮为防泄漏删掉了），
#   不注入就会 401 Unauthorized。必须在这里 source —— 而且要在下面 export
#   LD_LIBRARY_PATH **之前**，否则 toybox 的 cat/sh 会链接失败。
if [ -f /sdcard/jf_env.sh ]; then
  . /sdcard/jf_env.sh
fi

PID=""
for p in $(ls /proc | grep -E '^[0-9]+$'); do
  if [ -d "/proc/$p/root/opt/local-llm" ]; then PID=$p; break; fi
done

if [ -z "$PID" ]; then
  echo "[错误] 没找到运行 Jellyfin 的容器，请确认手机已开机、容器服务在运行"
  exit 1
fi

# 把最新脚本同步进容器
if [ -f /sdcard/batch_overview.py ]; then
  cat /sdcard/batch_overview.py > /proc/$PID/root/opt/local-llm/batch_overview.py
fi

ARGS="$(echo "$*" | sed 's/ --keep-alive//')"

# --only-ids 支持 @清单文件：把清单读成逗号串内联进参数。
# 内联而不是传路径，是因为容器内看不到 /sdcard 之外的宿主路径。
case "$ARGS" in
  *@/*)
    F=$(echo $ARGS | tr ' ' '\n' | sed -n 's/^@//p' | head -n1)
    if [ ! -f "$F" ]; then
      echo "[错误] 找不到 ID 清单文件：$F"
      exit 1
    fi
    IDS=$(tr ',\r\n' '\n\n\n' < "$F" \
          | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' \
          | sed '/^$/d' | tr '\n' ',' | sed 's/,$//')
    if [ -z "$IDS" ]; then
      echo "[错误] ID 清单文件为空：$F"
      exit 1
    fi
    ARGS=$(echo $ARGS | sed "s|@$F|$IDS|")
    ;;
esac

STOP_AFTER=1
case "$*" in
  *--keep-alive*) STOP_AFTER=0 ;;
esac
NEED_LLM=0
case "$ARGS" in
  *--apply*|*--sample*|*--chars*) NEED_LLM=1 ;;
esac

export LD_LIBRARY_PATH=/proc/$PID/root/lib/aarch64-linux-gnu:/proc/$PID/root/usr/lib/aarch64-linux-gnu:/lib64:/system/lib64
LD=/proc/$PID/root/lib/ld-linux-aarch64.so.1
NS=/proc/$PID/root/usr/bin/nsenter

$LD $NS -t $PID -m -p -i -u -- /bin/bash -c '
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
cd /opt/local-llm

NEED="$1"
STOP="$2"
shift 2

if [ "$NEED" = "1" ]; then
  if ! systemctl is-active --quiet llama-server; then
    echo "[1/3] 启动本地模型 ..."
    systemctl start llama-server
    code=000
    for i in $(seq 1 60); do
      code=$(curl -s -m 3 -o /dev/null -w "%{http_code}" http://127.0.0.1:11434/health)
      [ "$code" = "200" ] && break
      sleep 2
    done
    echo "[1/3] 模型就绪 health=$code"
  else
    echo "[1/3] 模型已在运行"
  fi
else
  echo "[1/3] 仅列清单，不启动模型"
fi

echo "[2/3] 开始处理简介"
python3 -u batch_overview.py "$@"
RC=$?

if [ "$NEED" = "1" ] && [ "$STOP" = "1" ]; then
  echo "[3/3] 关闭模型，释放内存"
  systemctl stop llama-server
else
  echo "[3/3] 模型状态未改动"
fi
exit $RC
' sh "$NEED_LLM" "$STOP_AFTER" $ARGS

RC=$?

# 从容器里导出统计报告与断点到手机共享目录，电脑侧再取回。
# ★ 禁止退回 `cat 源 > /sdcard/... 2>/dev/null`：源读不到时 cat 失败但重定向
#   已经建好文件，结果是 0 字节目标；电脑侧把它当「没有记录」，34 条变 0 条、
#   全量重翻（第 6.5 轮 §11.4 实测踩过）。这里先判源、再判目标字节数，失败删目标。
# ★★ 必须先 unset LD_LIBRARY_PATH：上面为了让容器的 ld-linux 跑起来 export 了
#   容器内的 aarch64 库路径，这个变量会一直留在本 shell 里。之后任何 toybox 命令
#   （cat/wc/rm，都是 /system/bin/toybox 的软链）都会报
#   `CANNOT LINK EXECUTABLE "cat": library "libc.so" ... not accessible` ——
#   这才是 /sdcard/overview_done.json 一直是 0 字节的真正原因（第 8 轮实测）。
unset LD_LIBRARY_PATH
unset LD_PRELOAD

export_file() {
  src="$1"
  dst="$2"
  name="$3"
  if [ ! -f "$src" ]; then
    echo "[警告] 容器内没有$name 文件，跳过导出"
    rm -f "$dst"
    return 1
  fi
  sz=$(wc -c < "$src" 2>/dev/null | tr -d ' ')
  if [ -z "$sz" ] || [ "$sz" -le 0 ]; then
    echo "[警告] ${name}源文件为 0 字节（不可读），已删除目标文件"
    rm -f "$dst"
    return 1
  fi
  if ! cat "$src" > "$dst" 2>/dev/null; then
    echo "[错误] 导出${name}失败，已删除目标文件"
    rm -f "$dst"
    return 1
  fi
  dsz=$(wc -c < "$dst" 2>/dev/null | tr -d ' ')
  if [ -z "$dsz" ] || [ "$dsz" -le 0 ]; then
    echo "[错误] 导出的${name}为 0 字节，已删除"
    rm -f "$dst"
    return 1
  fi
  echo "[导出] ${name} -> $dst（$dsz 字节）"
  return 0
}

export_file "/proc/$PID/root/opt/local-llm/overview_report.json" /sdcard/overview_report.json "报告"
export_file "/proc/$PID/root/opt/local-llm/overview_done.json" /sdcard/overview_done.json "断点"
exit $RC

#!/system/bin/sh
# 一键批量翻译简介：自动找容器 -> 同步脚本 -> 按需启动模型 -> 翻译 -> 关闭模型 -> 导出报告
# 参数原样传给 batch_overview.py： --sample 1 / --apply / --apply --limit 5 / --retry-failed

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

if [ "$1" = "1" ]; then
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
python3 -u batch_overview.py $3 $4 $5 $6 $7
RC=$?

if [ "$1" = "1" ] && [ "$2" = "1" ]; then
  echo "[3/3] 关闭模型，释放内存"
  systemctl stop llama-server
else
  echo "[3/3] 模型状态未改动"
fi
exit $RC
' sh "$NEED_LLM" "$STOP_AFTER" $ARGS

RC=$?
# 从容器里导出统计报告到手机共享目录，便于电脑侧取回
cat /proc/$PID/root/opt/local-llm/overview_report.json > /sdcard/overview_report.json 2>/dev/null
# 断点文件同样导出一份，电脑侧据此同步到 DATA_DIR（容器内原件保留，供跨次续传）
cat /proc/$PID/root/opt/local-llm/overview_done.json > /sdcard/overview_done.json 2>/dev/null
exit $RC

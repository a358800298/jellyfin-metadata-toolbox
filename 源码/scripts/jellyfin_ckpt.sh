#!/system/bin/sh
# 读容器内断点（需 root）。用法：su -c 'sh /sdcard/jellyfin_ckpt.sh'
# 单独成文件而不是内联到 adb shell：内联需要 "$p/root/..." 双引号，
# 经 Windows list2cmdline → adb → 设备 sh 三层转义会被啃坏。
for p in /proc/[0-9]*; do
  if [ -d "$p/root/opt/local-llm" ]; then
    f="$p/root/opt/local-llm/overview_done.json"
    if [ -f "$f" ]; then
      cat "$f"
      exit 0
    fi
  fi
done
echo "NO_CONTAINER_OR_NO_FILE" >&2
exit 3

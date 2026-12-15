"""支持 ``python -m chatsift``：定时任务在找不到 sift 可执行文件时的回退入口。"""

from chatsift.cli import main

if __name__ == "__main__":
    main()

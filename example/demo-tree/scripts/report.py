#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成资源盘点摘要。"""

import os


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    count = sum(len(files) for _, _, files in os.walk(root))
    print("演示项目共有 %d 个文件。" % count)


if __name__ == "__main__":
    main()

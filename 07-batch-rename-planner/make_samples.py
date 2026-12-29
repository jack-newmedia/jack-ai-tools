"""在项目目录创建六个纯文本样例，已有文件不覆盖。"""
from pathlib import Path


SAMPLES = {
    'IMG_0001.txt': '样例一：山坡与云朵。\n',
    '照片-final.md': '# 样例二\n\n仅用于演示命名。\n',
    '表格 (2).csv': '物品,数量\n铅笔,3\n白纸,8\n',
    'draft_v3.JSON': '{"主题": "春天", "版本": 3}\n',
    '旧版.notes.log': '样例五：草稿已保存。\n',
    '未分类': '没有扩展名的样例。\n',
}


def main():
    folder = Path(__file__).resolve().parent / 'sample_files'
    folder.mkdir(exist_ok=True)
    for name, data in SAMPLES.items():
        try:
            with (folder / name).open('x', encoding='utf-8') as file:
                file.write(data)
        except FileExistsError:
            print('跳过已有文件：', name)
        else:
            print('已生成：', name)


if __name__ == '__main__':
    main()

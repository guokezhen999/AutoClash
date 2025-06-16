from PIL import Image

# 导入 Pillow 库中的 Image 模块
from PIL import Image
import os  # 导入os模块用于路径操作


def resizeAndSaveImage(originalImagePath, resizedImagePath, newSize, quality=95):
    """
    缩放图片尺寸并保存。

    Args:
        originalImagePath (str): 原始图片的路径。
        resizedImagePath (str): 缩放后图片的保存路径。
        newSize (tuple): 一个包含新宽度和新高度的元组 (width, height)。
        quality (int): 保存 JPEG 图片时的质量 (1-100)，对于PNG等无损格式无效。
    """
    try:
        # 打开原始图片
        img = Image.open(originalImagePath)
        print(f"原始图片尺寸: {img.size}")  # img.size 是一个 (width, height) 元组

        # 缩放图片
        # Image.Resampling.LANCZOS 是高质量的下采样（缩小）滤镜
        # 其他选项包括 Image.Resampling.NEAREST, Image.Resampling.BILINEAR, Image.Resampling.BICUBIC
        resizedImg = img.resize(newSize, Image.Resampling.LANCZOS)
        print(f"缩放后图片尺寸: {resizedImg.size}")

        # 确保保存路径的目录存在
        os.makedirs(os.path.dirname(resizedImagePath), exist_ok=True)

        # 保存缩放后的图片
        # format 参数可以省略，Pillow 会根据文件扩展名自动推断
        # 对于 JPEG，可以指定 quality 参数
        # 对于 PNG，可以指定 compress_level 参数
        fileExtension = os.path.splitext(resizedImagePath)[1].lower()
        if fileExtension in ['.jpg', '.jpeg']:
            resizedImg.save(resizedImagePath, format='JPEG', quality=quality)
        else:
            # 对于其他格式（如 PNG），quality 参数通常无效
            resizedImg.save(resizedImagePath)  # Pillow 会根据扩展名选择格式

        print(f"图片已成功缩放并保存到: {resizedImagePath}")

    except FileNotFoundError:
        print(f"错误：找不到文件 {originalImagePath}")
    except Exception as e:
        print(f"处理图片时发生错误: {e}")


# --- 使用示例 ---
# 设置原始图片路径和保存路径
originalFile = '/path/to/your/original/image.png'  # 请替换为你的实际图片路径
resizedFile = '/path/to/your/resized/output/resized_image.png'  # 请替换为你希望保存的路径

# 设置新的尺寸 (宽度, 高度)
newWidth = 300
newHeight = 200
targetSize = (newWidth, newHeight)

# 调用函数
resizeAndSaveImage(originalFile, resizedFile, targetSize)


# --- 示例：按比例缩放 ---
def resizeImageByRatio(originalImagePath, resizedImagePath, scaleRatio, quality=95):
    """
    按比例缩放图片尺寸并保存。

    Args:
        originalImagePath (str): 原始图片的路径。
        resizedImagePath (str): 缩放后图片的保存路径。
        scaleRatio (float): 缩放比例 (例如, 0.5 表示缩小一半)。
        quality (int): 保存 JPEG 图片时的质量 (1-100)。
    """
    try:
        img = Image.open(originalImagePath)
        originalWidth, originalHeight = img.size

        newWidth = int(originalWidth * scaleRatio)
        newHeight = int(originalHeight * scaleRatio)
        newSize = (newWidth, newHeight)

        resizeAndSaveImage(originalImagePath, resizedImagePath, newSize, quality)

    except FileNotFoundError:
        print(f"错误：找不到文件 {originalImagePath}")
    except Exception as e:
        print(f"按比例缩放图片时发生错误: {e}")

originalFile = 'buttons/capital_entry.png'
resizedFileRatio = 'buttons/capital_entry.png'
ratio = 2.0 # 缩小到 50%
resizeImageByRatio(originalFile, resizedFileRatio, ratio)


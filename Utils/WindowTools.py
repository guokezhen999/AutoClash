import Quartz
import pyautogui
import subprocess
import os
import time
import sys
from PIL import Image
import cv2

def getWindowInfo(target_app_name=None):
    """
    获取屏幕上可见窗口的信息，可以选择性地按应用程序名称过滤。

    Args:
        target_app_name (str, optional): 目标应用程序的名称。如果为 None，则获取所有可见窗口。

    Returns:
        list: 包含窗口信息的字典列表。每个字典包含：
              'app_name': 应用程序名称 (kCGWindowOwnerName)
              'pid': 进程 ID (kCGWindowOwnerPID)
              'window_id': 窗口 ID (kCGWindowNumber)
              'window_name': 窗口标题 (kCGWindowName)
              'bounds': 包含 'X', 'Y', 'Width', 'Height' 的字典 (kCGWindowBounds)
              'layer': 窗口层级 (kCGWindowLayer)
    """

    windowList = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID
    )

    windows = []
    for window in windowList:
        try:
            app_name = window.get(Quartz.kCGWindowOwnerName)
            pid = window.get(Quartz.kCGWindowOwnerPID)
            window_id = window.get(Quartz.kCGWindowNumber)
            window_name = window.get(Quartz.kCGWindowName)  # 可能为空
            bounds = window.get(Quartz.kCGWindowBounds)
            layer = window.get(Quartz.kCGWindowLayer)

            if app_name and layer == 0 and bounds and \
                    (target_app_name is None or app_name.lower() == target_app_name.lower()):
                windows.append({
                    'app_name': app_name,
                    'pid': pid,
                    'window_id': window_id,
                    'window_name': window_name or "",  # 确保名称不是 None
                    'bounds': {
                        'X': int(bounds['X']),
                        'Y': int(bounds['Y']),
                        'Width': int(bounds['Width']),
                        'Height': int(bounds['Height'])
                    },
                    'layer': layer
                })
        except Exception as e:
            print(f"处理窗口时出错: {window}, 错误: {e}")

    return windows

def captureScreenRegion(regionRectangle, savePath="../cache/screenshotRegion.png"):
    """
    使用 macOS 的 screencapture 命令行工具捕获屏幕指定区域并保存。
    Args:
        regionRectangle (tuple): 一个包含四个整数的元组 (left, top, width, height)，
                                定义了要捕获的屏幕区域。
                                left: 区域左上角的 x 坐标。
                                top: 区域左上角的 y 坐标。
                                width: 区域的宽度。
                                height: 区域的高度。
        savePath (str, optional): 截图保存的完整路径或文件名。
                                  默认为 "screenshotRegionLowLevel.png"。
    Returns:
        PIL.Image.Image or None: 如果成功且 Pillow 安装，返回 Pillow Image 对象；否则返回 None。
        str or None: 如果成功，返回保存的文件路径；否则返回 None。
    """
    try:
        savePath = str(savePath)
        left = int(regionRectangle[0])
        top = int(regionRectangle[1])
        width = int(regionRectangle[2])
        height = int(regionRectangle[3])
        if width <= 0 or height <= 0:
            print(f"错误：区域宽度和高度必须为正数。收到的 width={width}, height={height}")
            return None, None

        regionString = f"{left},{top},{width},{height}"
        command = ['screencapture', '-x', f'-R{regionString}', savePath]
        # 添加一个小的延迟，有时有助于确保屏幕内容已稳定
        time.sleep(0.1)
        # 执行命令
        # check=True 会在命令返回非零退出码时抛出 CalledProcessError
        # capture_output=True 捕获 stdout 和 stderr
        # text=True 使 stdout 和 stderr 成为字符串
        result = subprocess.run(command, check=True, capture_output=True, text=True)
        # 检查命令是否成功执行（虽然 check=True 应该已经处理了错误）
        if result.returncode == 0:
            absolutePath = os.path.abspath(savePath)
            # 可选：尝试加载图像文件并返回 Pillow Image 对象
            try:
                imageObject = Image.open(absolutePath)
                return imageObject, absolutePath
            except FileNotFoundError:
                print(f"错误：截图文件未找到于 {absolutePath}")
                return None, absolutePath # 仍然返回路径，即使加载失败
            except Exception as img_err:
                print(f"加载截图文件时出错: {img_err}")
                return None, absolutePath # 仍然返回路径
        else:
            # 理论上 check=True 会阻止代码执行到这里，但作为保险
            print(f"screencapture 命令执行失败。返回码: {result.returncode}")
            print(f"错误输出: {result.stderr}")
            return None, None
    except subprocess.CalledProcessError as e:
        print(f"执行 screencapture 命令时出错: {e}")
        print(f"命令: {' '.join(e.cmd)}")
        print(f"返回码: {e.returncode}")
        print(f"输出: {e.output}")
        print(f"错误输出: {e.stderr}")
        if "are not allowed to capture the screen" in e.stderr or "cannot capture screen" in e.stderr:
             print("\n*** 重要提示: 这很可能是 macOS 屏幕录制权限问题。***")
             print("请检查: 系统设置 > 隐私与安全性 > 屏幕录制，确保你的终端或 IDE 有权限。")
        return None, None
    except FileNotFoundError:
        # 如果 'screencapture' 命令本身不存在 (极不可能在 macOS 上发生)
        print("错误: 'screencapture' 命令未找到。请确保你在 macOS 上运行。")
        return None, None
    except Exception as e:
        print(f"捕获屏幕区域时发生未知错误: {e}")
        return None, None

def activateApp(appName):
    """
        使用 AppleScript 按名称激活指定的应用程序，将其置于最前。
        Args:
            appName (str): 目标应用程序的准确名称 (与“应用程序”文件夹中的名称一致)。
        Returns:
            bool: 如果 AppleScript 命令成功执行，则返回 True；否则返回 False。
        """
    if sys.platform != 'darwin':
        print("错误：此功能需要 macOS 平台。")
        return False
    # 构建简单的 AppleScript 命令来激活应用
    appleScript = f"""
        tell application "{appName}"
            activate
        end tell
        """
    print(f"准备使用 AppleScript 激活应用程序 '{appName}'...")
    try:
        # 执行 osascript 命令
        process = subprocess.run(['osascript', '-e', appleScript],
                                 capture_output=True, text=True, check=False,
                                 encoding='utf-8')
        # 检查 osascript 的返回码
        if process.returncode == 0:
            print(f"AppleScript 成功激活或尝试激活 '{appName}'。")
            # 注意：activate 命令本身不保证应用之前未运行或一定能成功抢占焦点
            # 但对于已运行的应用，通常能将其窗口带到前面
            return True
        else:
            # osascript 命令本身执行失败
            print(f"执行 osascript 命令失败。返回码: {process.returncode}")
            error_output = process.stderr.strip()
            print(f"错误输出: {error_output}")
            if "Application can't be found" in error_output:
                print(f"错误：找不到名为 '{appName}' 的应用程序。请检查名称是否准确。")
            elif "assistive devices" in error_output.lower() or \
                    "accessibility" in error_output.lower() or \
                    "not allowed to send keystrokes" in error_output.lower() or \
                    "access for assistive devices is disabled" in error_output.lower() or \
                    error_output.endswith("(-1743)"):  # -1743 常见权限错误码
                print("\n*** 这很可能是 macOS '辅助功能' 权限问题！***")
                print("请检查: 系统设置 -> 隐私与安全性 -> 辅助功能")
            elif "(-600)" in error_output:  # -600 通常表示进程间通信问题，可能与应用无响应有关
                print(f"错误 (-600): 应用 '{appName}' 可能没有响应。")
            return False
    except FileNotFoundError:
        print("错误: 'osascript' 命令未找到。这不应该在 macOS 上发生。")
        return False
    except Exception as e:
        print(f"执行 AppleScript 时发生 Python 错误: {e}")
        return False

def cropImageByRelativeCoordinates(imagePath, relativeCoordinates):
    """
    从指定路径读取图像，并根据给定的相对坐标裁剪图像。
    Args:
        imagePath: 图像文件的路径 (字符串)。
        relativeCoordinates: 一个包含四个值的元组 (left, top, right, bottom)，
            表示裁剪区域的相对位置。
            这些值应该是 0 到 1 之间的浮点数，表示相对于图像宽度和高度的比例。
    Returns:
        裁剪后的图像 (NumPy 数组)，如果图像加载失败或坐标无效，则返回 None。
    """
    try:
        # 1. 加载图像
        image = cv2.imread(imagePath)
        if image is None:
            print(f"错误：无法加载图像 {imagePath}")
            return None
        # 2. 检查坐标有效性
        left, top, right, bottom = relativeCoordinates
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            print("错误：无效的相对坐标。请确保 0 <= left < right <= 1 且 0 <= top < bottom <= 1。")
            return None
        # 3. 计算绝对坐标
        height, width = image.shape[:2]
        leftAbsolute = int(left * width)
        topAbsolute = int(top * height)
        rightAbsolute = int(right * width)
        bottomAbsolute = int(bottom * height)
        # 4. 裁剪图像
        croppedImage = image[topAbsolute:bottomAbsolute, leftAbsolute:rightAbsolute]
        return croppedImage
    except Exception as e:
        print(f"发生错误：{e}")
        return None

def cropImageByCoordinates(imagePath, coordinates):
    """
    根据给定的相对坐标裁剪图像 (图像已通过 cv2.imread() 读取)。
    Args:
        image: 已经读取的图像 (NumPy 数组)。
        coordinates: 一个包含四个值的元组 (left, top, right, bottom)，
            表示裁剪区域的相对位置。
            这些值应该是 0 到 1 之间的浮点数，表示相对于图像宽度和高度的比例。
    Returns:
        裁剪后的图像 (NumPy 数组)，如果图像无效或坐标无效，则返回 None。
    """
    try:
        # 1. 检查图像是否有效
        image = cv2.imread(imagePath)
        if image is None:
            print(f"错误：无法加载图像 {imagePath}")
            return None
        # 2. 检查坐标有效性
        left, top, right, bottom = coordinates
        # 4. 裁剪图像
        croppedImage = image[top:bottom, left:right]
        return croppedImage
    except Exception as e:
        print(f"发生错误：{e}")
        return None



def cropImageByCoordinatesFromImage(image, coordinates):
    """
    根据给定的相对坐标裁剪图像 (图像已通过 cv2.imread() 读取)。
    Args:
        image: 已经读取的图像 (NumPy 数组)。
        coordinates: 一个包含四个值的元组 (left, top, right, bottom)，
            表示裁剪区域的相对位置。
            这些值应该是 0 到 1 之间的浮点数，表示相对于图像宽度和高度的比例。
    Returns:
        裁剪后的图像 (NumPy 数组)，如果图像无效或坐标无效，则返回 None。
    """
    try:
        # 1. 检查图像是否有效
        if image is None or image.size == 0:
            print("错误：输入图像为空。")
            return None
        # 2. 检查坐标有效性
        left, top, right, bottom = coordinates
        # 4. 裁剪图像
        croppedImage = image[top:bottom, left:right]
        return croppedImage
    except Exception as e:
        print(f"发生错误：{e}")
        return None


def test():
    windows = getWindowInfo()
    for window in windows:
        print(window)
    app = 'Safari浏览器'
    window = getWindowInfo(app)[0]
    bounds : dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    print(windowRegion)
    # activateApp(app)
    captureScreenRegion(windowRegion, "../res/store/switch_account_button.png")

    # captureScreenRegion(windowRegion, "../cache/relogin.png")

    # captureScreenRegion(windowRegion, "../cache/screenShot.png")
    # captureScreenRegion(windowRegion, "../res/capital/capitals/capital_main_10.png")
    # captureScreenRegion(windowRegion, "../res/armies/capital/skeleton_spell.png")
    # captureScreenRegion(windowRegion, "../res/capital/defence/giant_cannon_4.png")


import cv2
import numpy as np

# --- 全局变量，用于存储滑动条的 *初始* 值 ---
#     这些现在主要用于 trackbar 的初始化
# hMin_init, sMin_init, vMin_init = (44, 103, 190)
# hMax_init, sMax_init, vMax_init = (48, 115, 255)
hMin_init, sMin_init, vMin_init = (0, 186, 104)
hMax_init, sMax_init, vMax_init = (15, 202, 216)

# --- 回调函数：现在可以简化，因为它不强制约束 ---
#     实际上，在这个版本里，回调函数甚至可以不写任何东西，
#     因为我们会在主循环里读取所有值。但保留它作为 trackbar 的要求。
def onTrackbarChange(val):
    pass  # 不再需要在这里更新全局变量或强制约束


# --- 主程序 ---
if __name__ == "__main__":
    # 1. 加载你的游戏截图
    imagePath = '../cache/screenShot.png'  # <--- 请替换为你的截图路径
    img = cv2.imread(imagePath)
    if img is None:
        print(f"错误：无法加载图像 '{imagePath}'")
        exit()

    # 调整图像大小以便显示 (可选)
    scale_percent = 50  # percent of original size
    width = int(img.shape[1] * scale_percent / 100)
    height = int(img.shape[0] * scale_percent / 100)
    dim = (width, height)
    # 检查图像是否有效后再调整大小
    if width > 0 and height > 0:
        imgResized = cv2.resize(img, dim, interpolation=cv2.INTER_AREA)
    else:
        print("错误：图像尺寸无效，无法调整大小。")
        imgResized = img.copy()  # 使用原图继续，如果可能

    # 2. 转换到 HSV 颜色空间
    hsvImage = cv2.cvtColor(imgResized, cv2.COLOR_BGR2HSV)

    # 3. 创建一个窗口用于显示和调整
    cv2.namedWindow('HSV Tuner', cv2.WINDOW_NORMAL)
    cv2.resizeWindow('HSV Tuner', 600, 400)

    # 4. 创建滑动条来调整 H, S, V 的上下限 (使用初始值)
    cv2.createTrackbar('H_min', 'HSV Tuner', hMin_init, 179, onTrackbarChange)
    cv2.createTrackbar('S_min', 'HSV Tuner', sMin_init, 255, onTrackbarChange)
    cv2.createTrackbar('V_min', 'HSV Tuner', vMin_init, 255, onTrackbarChange)
    cv2.createTrackbar('H_max', 'HSV Tuner', hMax_init, 179, onTrackbarChange)
    cv2.createTrackbar('S_max', 'HSV Tuner', sMax_init, 255, onTrackbarChange)
    cv2.createTrackbar('V_max', 'HSV Tuner', vMax_init, 255, onTrackbarChange)

    print("调整滑动条以找到最佳 HSV 范围。按 'q' 退出。")
    print("提示：红色通常在 H=0-10 和 H=170-179 范围，可能需要分别调整或组合。")

    # --- 在循环外定义变量用于记录最终值 ---
    last_hMin, last_sMin, last_vMin = hMin_init, sMin_init, vMin_init
    last_hMax, last_sMax, last_vMax = hMax_init, sMax_init, vMax_init

    while True:
        # 5. 直接从滑动条读取当前的 H, S, V 上下限值
        hMin = cv2.getTrackbarPos('H_min', 'HSV Tuner')
        sMin = cv2.getTrackbarPos('S_min', 'HSV Tuner')
        vMin = cv2.getTrackbarPos('V_min', 'HSV Tuner')
        hMax = cv2.getTrackbarPos('H_max', 'HSV Tuner')
        sMax = cv2.getTrackbarPos('S_max', 'HSV Tuner')
        vMax = cv2.getTrackbarPos('V_max', 'HSV Tuner')

        # ******** 关键修复：确保 min <= max ********
        # 使用 min() 和 max() 来保证下限不超过上限，仅用于 inRange 计算
        actual_hMin = min(hMin, hMax)
        actual_hMax = max(hMin, hMax)
        actual_sMin = min(sMin, sMax)
        actual_sMax = max(sMin, sMax)
        actual_vMin = min(vMin, vMax)
        actual_vMax = max(vMin, vMax)
        # *****************************************

        # 6. 根据 *修正后* 的值定义 HSV 范围
        lowerBound = np.array([actual_hMin, actual_sMin, actual_vMin])
        upperBound = np.array([actual_hMax, actual_sMax, actual_vMax])

        # 7. 创建掩码
        mask = cv2.inRange(hsvImage, lowerBound, upperBound)

        # 8. (可选) 显示原始图像中被掩码覆盖的部分
        result = cv2.bitwise_and(imgResized, imgResized, mask=mask)

        # 9. 显示掩码和结果
        cv2.imshow('HSV Tuner', mask)
        cv2.imshow('Result (Mask Applied)', result)

        # 记录最后一次成功读取的滑动条值，用于退出时打印
        last_hMin, last_sMin, last_vMin = hMin, sMin, vMin
        last_hMax, last_sMax, last_vMax = hMax, sMax, vMax

        # 按 'q' 键退出循环
        key = cv2.waitKey(30)  # 稍微增加等待时间，减少CPU占用
        if key == ord('q') or key == 27:  # 兼容 'q' 或 Esc 键退出
            break

    # 10. 退出时打印最后一次读取的 *滑动条实际位置*
    print("\n最终确定的 HSV 范围 (滑动条位置，请根据需要调整或用于两个范围):")
    print(f"Lower: H={last_hMin}, S={last_sMin}, V={last_vMin}")
    print(f"Upper: H={last_hMax}, S={last_sMax}, V={last_vMax}")

    # 形成 Numpy 数组格式 (使用最后读取的滑动条值)
    print("\nNumpy 格式 (基于最后滑动条位置):")
    print(f"lowerRed = np.array([{last_hMin}, {last_sMin}, {last_vMin}])")
    print(f"upperRed = np.array([{last_hMax}, {last_sMax}, {last_vMax}])")

    # 如果需要强制 min <= max 的最终值输出，可以这样做：
    final_hMin = min(last_hMin, last_hMax)
    final_hMax = max(last_hMin, last_hMax)
    # ... 对 S 和 V 也这样做 ...
    # print("\nNumpy 格式 (强制 min <= max):")
    # print(f"lowerRed = np.array([{final_hMin}, {final_sMin}, {final_vMin}])")
    # print(f"upperRed = np.array([{final_hMax}, {final_sMax}, {final_vMax}])")

    cv2.destroyAllWindows()


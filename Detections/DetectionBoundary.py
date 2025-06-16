import cv2
import numpy as np
import os
import math
import random
from enum import Enum

from Utils.AutoOperations import DeployDirection


def detectBoundaryHSV(imgPath, lowerRed1, upperRed1, lowerRed2=None, upperRed2=None,
                         morphKernelSize=(5,5), morphIterations=2,
                         minContourLength=50):
    """
    仅使用 HSV 颜色过滤来识别红色边界线并找到其轮廓。
    移除了 Canny 边缘检测步骤。
    Args:
        image (np.array): 输入的 BGR 图像。
        lowerRed1 (np.array): 第一个红色范围的 HSV 下限 (e.g., [0, 120, 100])。
        upperRed1 (np.array): 第一个红色范围的 HSV 上限 (e.g., [10, 255, 255])。
        lowerRed2 (np.array, optional): 第二个红色范围的 HSV 下限 (e.g., [170, 120, 100])。Defaults to None.
        upperRed2 (np.array, optional): 第二个红色范围的 HSV 上限 (e.g., [179, 255, 255])。Defaults to None.
        morphKernelSize (tuple): 形态学闭运算核的大小。Defaults to (5, 5).
                                 对于纯 HSV 过滤，闭运算有助于连接断裂的红线。
                                 设为 None 或 iterations=0 可禁用。
        morphIterations (int): 形态学闭运算的迭代次数。Defaults to 2.
        minContourLength (int): 筛选轮廓的最小周长。Defaults to 50.
    Returns:
        list: 有效的红色边界轮廓列表。
    """
    if not os.path.exists(imgPath):
        print(f"错误：模板图像文件未找到: {imgPath}")
        return None
    image = cv2.imread(imgPath, cv2.IMREAD_COLOR)

    if lowerRed1 is None or upperRed1 is None:
         print("错误：必须提供至少一个有效的 HSV 红色范围 (lowerRed1, upperRed1)。")
         return []
    # 1. 转换到 HSV 颜色空间
    hsvImage = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # 2. 创建完整的红色区域掩码
    # 计算第一个范围的掩码
    mask1 = cv2.inRange(hsvImage, lowerRed1, upperRed1)
    # 如果提供了第二个范围，计算并合并掩码
    if lowerRed2 is not None and upperRed2 is not None:
        mask2 = cv2.inRange(hsvImage, lowerRed2, upperRed2)
        # 使用 bitwise_or 合并两个掩码
        mask = cv2.bitwise_or(mask1, mask2)
    else:
        # 如果没有第二个范围，就用第一个掩码作为最终掩码
        mask = mask1
    # (调试用) 显示原始的红色掩码
    # cv2.imshow("Raw Red Mask (HSV only)", mask)
    # cv2.waitKey(1)
    # 3. (强烈推荐) 形态学操作 - 直接在颜色掩码上进行闭运算
    #    这有助于连接红线中可能存在的断点或小孔，并平滑边缘。
    if morphKernelSize and morphIterations > 0:
        kernel = np.ones(morphKernelSize, np.uint8)
        # 使用闭运算（先膨胀后腐蚀）来填充小的空洞和连接接近的区域
        processedMask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel, iterations=morphIterations)
        # (可选) 如果有小的噪点，可以再加一个开运算（先腐蚀后膨胀）
        # processedMask = cv2.morphologyEx(processedMask, cv2.MORPH_OPEN, kernel, iterations=1)
    else: # 如果不进行形态学操作
        processedMask = mask
    # (调试用) 显示形态学处理后的掩码
    # cv2.imshow("Processed Red Mask (HSV only)", processedMask)
    # cv2.waitKey(1)
    # 4. 查找轮廓 (直接在处理后的颜色掩码上查找)
    # 使用处理后的 processedMask 进行查找
    contours, _ = cv2.findContours(processedMask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # 5. 筛选轮廓 (根据周长，使用传入的阈值)
    #    你可能需要根据纯 HSV 掩码的效果调整 minContourLength
    validContours = [cnt for cnt in contours if cv2.arcLength(cnt, True) > minContourLength]
    # (调试用) 在原图上绘制找到的轮廓
    # debugImage = image.copy()
    # cv2.drawContours(debugImage, validContours, -1, (0, 255, 0), 2)
    # cv2.imshow("Detected Boundary HSV", debugImage)
    # cv2.waitKey(1000000)
    return validContours

def analyzePolylineSegments(contour, epsilonFactor=0.01, minSegmentLength=20):
    """
    将轮廓近似为多段线，分析每个有效线段的方向（角度）并存储。
    Args:
        contour (np.array): 输入的轮廓 (n, 1, 2)。
        epsilonFactor (float): 用于 cv2.approxPolyDP 的因子，控制逼近精度。默认为 0.01。
        minSegmentLength (int): 线段被认为有效的最小长度（像素）。默认为 20。
    Returns:
        list: 一个元组列表，每个元组代表一个有效线段：
              ( (startX, startY), (endX, endY), angle_degrees, length )
              其中 angle_degrees 是线段相对于X轴正方向的角度 (-180 到 180)。
    """
    if contour is None or len(contour) < 3:
        print("警告：轮廓无效或太短，无法进行多边形逼近。")
        return []
    # 1. 逼近轮廓
    arcLength = cv2.arcLength(contour, False)
    epsilon = epsilonFactor * arcLength
    approxPoly = cv2.approxPolyDP(contour, epsilon, False)
    if len(approxPoly) < 2:
        print("警告：多边形逼近后的顶点太少，无法形成线段。")
        return []
    analyzedSegments = []
    # 2. 遍历顶点获取线段
    for i in range(len(approxPoly) - 1):
        startPoint = tuple(approxPoly[i][0])
        endPoint = tuple(approxPoly[i + 1][0])
        # 3. 计算线段属性
        deltaX = float(endPoint[0] - startPoint[0])
        deltaY = float(endPoint[1] - startPoint[1])  # Y向下增加
        length = math.sqrt(deltaX ** 2 + deltaY ** 2)
        # 4. 按长度过滤
        if length < minSegmentLength:
            continue
        # 5. 计算角度 (不再有方向过滤)
        # math.atan2(y, x) 返回从x轴正向到点(x,y)的角度（弧度），范围(-pi, pi]
        # 对于屏幕坐标系(dx, dy)，它给出线段向量相对于水平向右方向的角度
        angleRad = math.atan2(deltaY, deltaX)
        angleDeg = math.degrees(angleRad)  # 转换为度数 (-180 到 180)
        analyzedSegments.append((startPoint, endPoint, angleDeg, length))
    print(
        f"通过多边形逼近找到 {len(approxPoly)} 个顶点，分析了 {len(analyzedSegments)} 个长度超过 {minSegmentLength} 的线段。")
    return analyzedSegments

def analyzeAllPolylineSegments(contours, epsilonFactor=0.01, minSegmentLength=20):
    allSegments = []
    for contour in contours:
        segments = analyzePolylineSegments(contour, epsilonFactor, minSegmentLength)
        allSegments.extend(segments)
    return allSegments

def visualizeSegments(imageSource, segments, outputImagePath=None,
                       segmentColor=(0, 0, 255), segmentThickness=2, # BGR: Red
                       textColor=(255, 255, 255), fontScale=0.4, # White
                       showAngle=True, showIndex=True, showLength=False,
                       windowTitle="Segment Visualization"):
    """
    在图像上可视化分析出的线段。
    Args:
        imageSource (str or np.ndarray): 图片的文件路径 或 已加载的OpenCV图像(BGR格式)。
        segments (list): analyzePolylineSegments 返回的线段列表。
                       每个元素是 ((startX, startY), (endX, endY), angle_degrees, length)。
        outputImagePath (str, optional): 如果提供，则将结果保存到此路径。默认为 None (不保存)。
        segmentColor (tuple, optional): 绘制线段的 BGR 颜色。默认为红色。
        segmentThickness (int, optional): 线段的粗细。默认为 2。
        textColor (tuple, optional): 标注文本的 BGR 颜色。默认为白色。
        fontScale (float, optional): 标注文本的大小。默认为 0.4。
        showAngle (bool, optional): 是否在线段中点标注角度。默认为 True。
        showIndex (bool, optional): 是否在线段中点标注索引号。默认为 True。
        showLength (bool, optional): 是否在线段中点标注长度。默认为 False。
        windowTitle (str, optional): cv2.imshow 显示窗口的标题。
    Returns:
        np.ndarray or None: 绘制了线段的图像 (BGR numpy array)。如果图像加载失败则返回 None。
    """
    # 1. 加载或复制图像
    if isinstance(imageSource, str):
        if not os.path.exists(imageSource):
            print(f"错误：图片文件不存在 {imageSource}")
            return None
        image = cv2.imread(imageSource)
        if image is None:
            print(f"错误：无法使用 OpenCV 加载图片 {imageSource}")
            return None
        print(f"成功从路径加载图片: {imageSource}")
    elif isinstance(imageSource, np.ndarray):
        image = imageSource.copy() # 使用副本，避免修改原始图像
        print("使用已加载的 NumPy 图像数组。")
    else:
        print("错误：imageSource 必须是文件路径(str)或 NumPy 数组。")
        return None
    # 2. 遍历线段并绘制
    if not segments:
        print("警告：传入的 segments 列表为空，没有线段可以绘制。")
        # 仍然可以显示/保存原图
    else:
        print(f"开始绘制 {len(segments)} 条线段...")
        for i, segment in enumerate(segments):
            try:
                startPt, endPt, angle, length = segment
                # 确保点是整数元组
                startPt_int = (int(round(startPt[0])), int(round(startPt[1])))
                endPt_int = (int(round(endPt[0])), int(round(endPt[1])))
                # 绘制线段
                cv2.line(image, startPt_int, endPt_int, segmentColor, segmentThickness)
                # 计算标注位置 (线段中点)
                midX = int((startPt_int[0] + endPt_int[0]) / 2)
                midY = int((startPt_int[1] + endPt_int[1]) / 2)
                # 准备标注文本
                labelParts = []
                if showIndex:
                    labelParts.append(f"[{i}]")
                if showAngle:
                    labelParts.append(f"{angle:.0f}d") # d for degrees
                if showLength:
                    labelParts.append(f"L{length:.0f}")
                labelText = " ".join(labelParts)
                # 绘制标注文本 (稍微向上偏移一点)
                if labelText:
                    textSize, _ = cv2.getTextSize(labelText, cv2.FONT_HERSHEY_SIMPLEX, fontScale, 1)
                    textX = midX - textSize[0] // 2 # 居中显示
                    textY = midY - 5 - textSize[1] // 2 # 放在线段上方一点
                    # 添加一个小的背景框使文字更清晰 (可选)
                    # cv2.rectangle(image, (textX - 2, textY - textSize[1] - 2), (textX + textSize[0] + 2, textY + 2), (50, 50, 50), -1)
                    cv2.putText(image, labelText, (textX, textY + textSize[1]), # putText 的 y 坐标是基线
                                cv2.FONT_HERSHEY_SIMPLEX, fontScale, textColor, 1, cv2.LINE_AA)
            except Exception as e:
                print(f"警告：绘制第 {i} 条线段时出错: {e}")
                continue # 跳过有问题的线段
    # 3. 显示图像 (使用传入的标题)
    try:
        cv2.imshow(windowTitle, image)
        print(f"图像已在窗口 '{windowTitle}' 中显示。按任意键关闭此窗口...")
        cv2.waitKey(0)
        cv2.destroyWindow(windowTitle) # 只关闭这个特定的窗口
    except Exception as e:
        print(f"错误：无法显示图像窗口 '{windowTitle}': {e}")
    # 4. 保存图像 (如果指定了路径)
    if outputImagePath:
        try:
            outputDir = os.path.dirname(outputImagePath)
            if outputDir and not os.path.exists(outputDir):
                os.makedirs(outputDir) # 创建输出目录（如果不存在）
            success = cv2.imwrite(outputImagePath, image)
            if success:
                print(f"可视化结果已保存到: {outputImagePath}")
            else:
                print(f"错误：无法将图像保存到 {outputImagePath}")
        except Exception as e:
            print(f"错误：保存图像时发生异常: {e}")
    return image

def generateDeployPoints(segments, imageWidth, imageHeight,
                         globalDirection: DeployDirection,
                         pointsPerSegment=5, minOffset=15, maxOffset=40,
                         avoidBottomMargin=100, maxTotalPoints=None):
    """
    根据线段列表，在指定的全局方向上生成随机偏移的部署点。
    Args:
        segments (list): analyzePolylineSegments 返回的线段列表。
        imageWidth (int): 图像/屏幕的宽度。
        imageHeight (int): 图像/屏幕的高度。
        globalDirection (DeployDirection): 使用哪个全局方向进行偏移 (UP, DOWN, LEFT, RIGHT)。
        pointsPerSegment (int): 尝试为每个线段生成的目标点数。
        minOffset (int): 最小偏移距离。
        maxOffset (int): 最大偏移距离。
        avoidBottomMargin (int): 屏幕底部需要避开的UI区域高度。
        maxTotalPoints (int, optional): 返回的总点数的最大限制。
    Returns:
        list: 生成的部署点坐标列表 [(x1, y1), (x2, y2), ...]。
    """
    allGeneratedPoints = []
    if not segments:
        print("警告：没有线段传入 generateDeployPoints，无法生成点。")
        return []
    # 从枚举获取全局单位法线向量 (globalNx, globalNy)
    globalNx, globalNy = globalDirection.value
    print(f"开始生成部署点，使用全局方向: {globalDirection.name} ({globalNx}, {globalNy})")
    print(f"参数: pointsPerSegment={pointsPerSegment}, offset=[{minOffset},{maxOffset}], avoidBottom={avoidBottomMargin}")
    for i, segment in enumerate(segments):
        startPt, endPt, _, length = segment
        sx, sy = startPt
        ex, ey = endPt
        # 线段本身的向量 (用于在线段上取点)
        deltaX = float(ex - sx)
        deltaY = float(ey - sy)
        # --- 核心修改：不再计算或使用局部法线 ---
        # n1x, n1y, n2x, n2y = ... (这些都不需要了)
        segmentPoints = []
        attempts = 0
        maxAttemptsPerSegment = pointsPerSegment * 5 # 增加尝试次数
        while len(segmentPoints) < pointsPerSegment and attempts < maxAttemptsPerSegment:
            attempts += 1
            # 在线段上随机取一点 (px, py)
            ratio = random.random()
            px = sx + deltaX * ratio
            py = sy + deltaY * ratio
            # 随机偏移距离
            offset = random.uniform(minOffset, maxOffset)
            # 计算部署点坐标，使用全局方向向量进行偏移
            deployX = int(round(px + globalNx * offset))
            deployY = int(round(py + globalNy * offset))
            # 检查点是否有效 (边界和底部边距)
            if (0 <= deployX < imageWidth and
                0 <= deployY < (imageHeight - avoidBottomMargin)):
                segmentPoints.append((deployX, deployY))
            # else:
            #     print(f"  -> 点 ({deployX}, {deployY}) 无效") # 调试
        allGeneratedPoints.extend(segmentPoints)
    print(f"总共生成了 {len(allGeneratedPoints)} 个潜在部署点。")
    # 限制总点数
    if maxTotalPoints is not None and len(allGeneratedPoints) > maxTotalPoints:
        print(f"点数超过限制 {maxTotalPoints}，随机抽取...")
        deployPoints = random.sample(allGeneratedPoints, maxTotalPoints)
        print(f"最终保留 {len(deployPoints)} 个点。")
    else:
        deployPoints = allGeneratedPoints
    random.shuffle(deployPoints)
    return deployPoints

def visualizePoints(imageSource, points, outputImagePath=None,
                    pointColor=(255, 0, 0), pointRadius=4, pointThickness=-1, # BGR: Blue, filled
                    windowTitle="Point Visualization",
                    segmentsToDraw=None, segmentColor=(0, 0, 255), segmentThickness=1): # Optional: draw segments too
    """
    在图像上可视化点列表。
    Args:
        imageSource (str or np.ndarray): 图片的文件路径 或 已加载的OpenCV图像(BGR格式)。
        points (list): 要可视化的点坐标列表 [(x1, y1), (x2, y2), ...]。
        outputImagePath (str, optional): 如果提供，则将结果保存到此路径。默认为 None (不保存)。
        pointColor (tuple, optional): 绘制点的 BGR 颜色。默认为蓝色。
        pointRadius (int, optional): 点的半径。默认为 4。
        pointThickness (int, optional): 点的轮廓粗细。-1 表示填充。默认为 -1。
        windowTitle (str, optional): cv2.imshow 显示窗口的标题。
        segmentsToDraw (list, optional): 可选的线段列表，用于在同张图上绘制背景。
        segmentColor (tuple, optional): 线段的 BGR 颜色。
        segmentThickness (int, optional): 线段的粗细。
    Returns:
        np.ndarray or None: 绘制了点的图像 (BGR numpy array)。如果图像加载失败则返回 None。
    """
    # 1. 加载或复制图像
    if isinstance(imageSource, str):
        if not os.path.exists(imageSource):
            print(f"错误：图片文件不存在 {imageSource}")
            return None
        image = cv2.imread(imageSource)
        if image is None:
            print(f"错误：无法使用 OpenCV 加载图片 {imageSource}")
            return None
        print(f"成功从路径加载图片: {imageSource}")
    elif isinstance(imageSource, np.ndarray):
        image = imageSource.copy() # 使用副本
        print("使用已加载的 NumPy 图像数组。")
    else:
        print("错误：imageSource 必须是文件路径(str)或 NumPy 数组。")
        return None
    # 2. (可选) 绘制背景线段
    if segmentsToDraw:
        print(f"绘制 {len(segmentsToDraw)} 条背景线段...")
        for seg in segmentsToDraw:
            startPt, endPt, _, _ = seg
            startPtInt = (int(round(startPt[0])), int(round(startPt[1])))
            endPtInt = (int(round(endPt[0])), int(round(endPt[1])))
            cv2.line(image, startPtInt, endPtInt, segmentColor, segmentThickness)
    # 3. 绘制点
    if not points:
        print("警告：传入的 points 列表为空，没有点可以绘制。")
    else:
        print(f"开始绘制 {len(points)} 个点...")
        for i, point in enumerate(points):
            try:
                # 确保坐标是整数
                pointInt = (int(round(point[0])), int(round(point[1])))
                cv2.circle(image, pointInt, pointRadius, pointColor, pointThickness)
            except Exception as e:
                print(f"警告：绘制第 {i} 个点 {point} 时出错: {e}")
                continue
    # 4. 显示图像
    try:
        cv2.imshow(windowTitle, image)
        print(f"图像已在窗口 '{windowTitle}' 中显示。按任意键关闭此窗口...")
        cv2.waitKey(0)
        cv2.destroyWindow(windowTitle) # 只关闭这个特定的窗口
    except Exception as e:
        print(f"错误：无法显示图像窗口 '{windowTitle}': {e}")
    # 5. 保存图像 (如果指定了路径)
    if outputImagePath:
        try:
            outputDir = os.path.dirname(outputImagePath)
            if outputDir and not os.path.exists(outputDir):
                os.makedirs(outputDir)
            success = cv2.imwrite(outputImagePath, image)
            if success:
                print(f"点可视化结果已保存到: {outputImagePath}")
            else:
                print(f"错误：无法将图像保存到 {outputImagePath}")
        except Exception as e:
            print(f"错误：保存图像时发生异常: {e}")
    return image

def detectHsvRegionCoordinates(imagePath, lowerHsv, upperHsv, region=(0.0, 0.0, 1.0, 1.0), minArea=20):
    """
    根据 HSV 颜色范围检测图像中的特定区域，并返回该区域的坐标数组。
    去除面积小于 minArea 的细碎区域。
    Args:
        image: 输入图像 (NumPy 数组，BGR 格式)。
        lowerHsv: HSV 颜色范围的下界 (NumPy 数组或列表)。
        upperHsv: HSV 颜色范围的上界 (NumPy 数组或列表)。
        minArea: 最小轮廓面积，小于此面积的轮廓将被忽略 (默认为 100 像素)。
    Returns:
        一个 NumPy 数组，包含指定 HSV 颜色范围内的区域的坐标 (x, y)。
        如果没有找到任何区域，则返回一个空的 NumPy 数组。
    """
    try:
        image = cv2.imread(imagePath)
        if image is None:
            print(f"错误：无法加载图像 {imagePath}")
            return None
    except Exception as e:
        print(f"加载图像时发生错误: {e}")
        return None

    height, width = image.shape[:2]
    topLeftX = int(region[0] * width)
    topLeftY = int(region[1] * height)
    bottomRightX = int(region[2] * width)
    bottomRightY = int(region[3] * height)

    # 4. 裁剪图像
    image = image[topLeftY:bottomRightY, topLeftX:bottomRightX]

    # 2. 转换到 HSV 颜色空间
    hsvImage = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    # 3. 创建掩码
    mask = cv2.inRange(hsvImage, lowerHsv, upperHsv)
    # 4. 查找轮廓
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    # 5. 提取坐标，并进行面积过滤
    coordinates = []
    for contour in contours:
        area = cv2.contourArea(contour)  # 计算轮廓面积
        if area >= minArea:
            for point in contour:
                x, y = point[0]
                coordinates.append((x + topLeftX, y + topLeftY))
    return np.array(coordinates)



def test1():
    lower_red_1 = (0, 184, 104)
    upper_red_1 = (15, 202, 216)
    img_path = "../cache/screenShot.png"
    image = cv2.imread(img_path)
    height, width = image.shape[:2]
    print(width, height)
    contours = detectBoundaryHSV(img_path, lower_red_1, upper_red_1, minContourLength=200)
    print(len(contours))
    segments = analyzeAllPolylineSegments(contours, epsilonFactor=0.02, minSegmentLength=50)
    for segment in segments:
        print(segment)
    points = generateDeployPoints(segments, width, height, DeployDirection.UP)

    visualizeSegments(img_path, segments)
    visualizePoints(image, points)

# if __name__ == '__main__':
    # lower = (50, 73, 144)
    # higher = (60, 103, 183)
    # redCoordinates = detectHsvRegionCoordinates("../cache/screenShot.png", lower, higher)
    # print(len(redCoordinates))

    # lower = (44, 103, 190)
    # upper = (48, 115, 255)
    # coordinates = detectHsvRegionCoordinates("../cache/screenShot.png", lower, upper, minArea=50)
    # print(len(coordinates), coordinates)

    # visualization = image.copy()  # 创建原始图像的副本，以免修改原始图像
    # if len(redCoordinates) > 0:
    #     print("检测到红色区域，坐标数量:", len(redCoordinates))
    #     # 在图像上绘制红色点
    #     for x, y in redCoordinates:
    #         cv2.circle(visualization, (x, y), 2, (0, 255, 0), -1)  # 绿色圆点，半径 2
    #     cv2.imshow("Original Image", image)
    #     cv2.imshow("Detected Red Region (Coordinates)", visualization)  # 显示可视化图像
    #     cv2.waitKey(0)
    #     cv2.destroyAllWindows()
    # else:
    #     print("没有检测到红色区域。")
    #     cv2.imshow("Original Image", image)  # 仍然显示原始图像
    #     cv2.waitKey(0)
    #     cv2.destroyAllWindows()
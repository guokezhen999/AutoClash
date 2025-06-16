import cv2
import numpy as np
import os
import imutils # 用于方便地调整图像大小，需要 pip install imutils
import easyocr

def preprocessImage(image, method='blur'):
    """
    对图像进行预处理。

    Args:
        image (numpy.ndarray): 输入图像 (通常是 BGR 格式)。
        method (str): 预处理方法: 'gray', 'blur', 'canny', 'none'.
                      'gray': 转灰度图。
                      'blur': 转灰度图并进行高斯模糊。
                      'canny': 转灰度图，模糊，然后进行 Canny 边缘检测。
                      'none': 不进行处理 (返回原始图像的灰度版本)。

    Returns:
        numpy.ndarray: 预处理后的图像 (灰度图或边缘图)。
    """
    if len(image.shape) == 3: # 如果是彩色图，先转灰度
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else: # 如果已经是单通道（灰度），直接使用
        gray = image

    if method == 'blur':
        # 使用 5x5 的高斯核进行模糊，可以减少噪点
        processed = cv2.GaussianBlur(gray, (5, 5), 0)
    elif method == 'canny':
        # Canny 边缘检测前通常也需要模糊
        blurred = cv2.GaussianBlur(gray, (5, 5), 0)
        # Canny 的两个阈值可能需要根据图像内容调整
        processed = cv2.Canny(blurred, 50, 150)
    elif method == 'gray':
        processed = gray
    elif method == 'none':
         processed = gray # 至少转为灰度图，因为 matchTemplate 通常在灰度图上效果更好
    else:
        print(f"警告：未知的预处理方法 '{method}'，将仅使用灰度图。")
        processed = gray

    return processed

def findTemplateSingle(
        mainImagePath,
        templateImagePath,
        threshold=0.7, # 阈值需要根据实际情况调整，TM_CCOEFF_NORMED 结果接近 1 最好
        scales=np.linspace(0.7, 1.3, 30), # 尝试从 70% 到 130% 缩放，分 30 步
        preprocessingMethod='blur', # 选用 'gray', 'blur', 'canny', 或 'none'
        debugVisualize=True # 是否显示带标注的结果图
    ):
    """
    在主图像中使用多尺度模板匹配查找模板，包含预处理和结果标注。
    Args:
        mainImagePath (str): 主图像（屏幕截图）的文件路径。
        templateImagePath (str): 模板图像（要查找的元素）的文件路径。
        threshold (float): 匹配得分阈值 (0.0 到 1.0)。
        scales (iterable): 包含要尝试的缩放比例的列表或数组。
        preprocessingMethod (str): 应用于主图和模板的预处理方法。
        debugVisualize (bool): 是否显示带有边界框的调试图像。
    Returns:
        tuple or None: 如果找到匹配，返回一个元组:
                       (bestMatchDict, annotatedImage)
                       其中 bestMatchDict 包含 'topLeft', 'bottomRight', 'center',
                       'confidence', 'scale'。annotatedImage 是带有标注的原始主图像副本。
                       如果未找到匹配，返回 None。
    """
    # --- 1. 加载图像 ---
    if not os.path.exists(mainImagePath):
        print(f"错误：主图像文件未找到: {mainImagePath}")
        return None
    if not os.path.exists(templateImagePath):
        print(f"错误：模板图像文件未找到: {templateImagePath}")
        return None
    mainImageOriginal = cv2.imread(mainImagePath, cv2.IMREAD_COLOR)
    templateOriginal = cv2.imread(templateImagePath, cv2.IMREAD_COLOR)
    if mainImageOriginal is None:
        print(f"错误：无法加载主图像: {mainImagePath}")
        return None
    if templateOriginal is None:
        print(f"错误：无法加载模板图像: {templateImagePath}")
        return None
    mainH, mainW = mainImageOriginal.shape[:2]
    templateH_orig, templateW_orig = templateOriginal.shape[:2]
    # --- 2. & 3. 预处理主图 ---
    print(f"对主图应用预处理方法: '{preprocessingMethod}'")
    mainProcessed = preprocessImage(mainImageOriginal, method=preprocessingMethod)
    # --- 初始化最佳匹配跟踪变量 ---
    bestMatch = None # 用于存储全局最佳匹配的信息
    print(f"开始在 {len(scales)} 个尺度上进行模板匹配...")
    # --- 4. 迭代尺度 ---
    for scale in scales:
        # --- 5. 缩放模板 ---
        # 保持宽高比进行缩放
        resizedTemplateOriginal = imutils.resize(templateOriginal, width=int(templateW_orig * scale))
        # 或者使用 OpenCV 自带的 resize:
        # newW = int(templateW_orig * scale)
        # newH = int(templateH_orig * scale)
        # if newW <= 0 or newH <=0: continue # 避免无效尺寸
        # resizedTemplateOriginal = cv2.resize(templateOriginal, (newW, newH), interpolation=cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LINEAR)
        rH, rW = resizedTemplateOriginal.shape[:2]
        # 如果缩放后的模板比主图还大，或者尺寸无效，则跳过
        if rW > mainW or rH > mainH or rW == 0 or rH == 0:
            # print(f"  跳过尺度 {scale:.2f}: 模板尺寸 ({rW}x{rH}) 超出主图 ({mainW}x{mainH})")
            continue
        # --- 5. (续) 预处理缩放后的模板 ---
        # 应用与主图相同的预处理
        templateProcessed = preprocessImage(resizedTemplateOriginal, method=preprocessingMethod)
        # --- 6. 模板匹配 ---
        # 确保预处理后的图像是单通道的 (灰度或边缘图)
        if len(mainProcessed.shape) >= 3 or len(templateProcessed.shape) >= 3:
             print(f"错误：预处理后的图像不是单通道！主图 shape: {mainProcessed.shape}, 模板 shape: {templateProcessed.shape}")
             # 可以尝试强制转灰度，但意味着预处理逻辑有问题
             # mainProcessed = cv2.cvtColor(mainProcessed, cv2.COLOR_BGR2GRAY) if len(mainProcessed.shape) >= 3 else mainProcessed
             # templateProcessed = cv2.cvtColor(templateProcessed, cv2.COLOR_BGR2GRAY) if len(templateProcessed.shape) >= 3 else templateProcessed
             return None # 或者直接返回错误
        matchMethod = cv2.TM_CCOEFF_NORMED # 归一化相关系数匹配，结果越接近1越好
        resultMap = cv2.matchTemplate(mainProcessed, templateProcessed, matchMethod)
        # --- 7. 查找当前尺度的最佳匹配 ---
        minVal, maxVal, minLoc, maxLoc = cv2.minMaxLoc(resultMap)
        # 对于 TM_CCOEFF_NORMED, 我们关心 maxVal 和 maxLoc
        currentScore = maxVal
        currentTopLeft = maxLoc
        # --- 8. 更新全局最佳匹配 ---
        if currentScore >= threshold:
            # print(f"  尺度 {scale:.2f}: 找到潜在匹配，得分 {currentScore:.4f}")
            # 如果这是第一个超过阈值的匹配，或者当前得分比已找到的最佳匹配还要高
            if bestMatch is None or currentScore > bestMatch['confidence']:
                # 计算坐标
                topLeft = currentTopLeft
                bottomRight = (topLeft[0] + rW, topLeft[1] + rH)
                centerX = topLeft[0] + rW // 2
                centerY = topLeft[1] + rH // 2
                centerPos = (centerX, centerY)
                print(f"==> 更新最佳匹配: 尺度 {scale:.2f}, 得分 {currentScore:.4f}, 左上角 {topLeft}")
                bestMatch = {
                    'topLeft': topLeft,
                    'bottomRight': bottomRight,
                    'center': centerPos,
                    'confidence': currentScore,
                    'scale': scale,
                    'width': rW, # 记录匹配时的宽度
                    'height': rH  # 记录匹配时的高度
                }
        # else:
            # print(f"  尺度 {scale:.2f}: 最高得分 {currentScore:.4f} < 阈值 {threshold}")
    # --- 循环结束 ---
    # --- 9. 标注结果 (如果找到匹配) ---
    if bestMatch is not None:
        print(f"\n匹配完成！找到最佳匹配：")
        print(f"  尺度: {bestMatch['scale']:.2f}")
        print(f"  置信度: {bestMatch['confidence']:.4f}")
        print(f"  左上角坐标: {bestMatch['topLeft']}")
        print(f"  右下角坐标: {bestMatch['bottomRight']}")
        print(f"  中心点坐标: {bestMatch['center']}")
        # 创建一个原始主图像的副本用于绘制，避免修改原图数据
        annotatedImage = mainImageOriginal.copy()
        # 绘制矩形框 (绿色，线宽为 2)
        cv2.rectangle(annotatedImage, bestMatch['topLeft'], bestMatch['bottomRight'], (0, 255, 0), 2)
        # 绘制中心点 (红色实心圆)
        cv2.circle(annotatedImage, bestMatch['center'], 5, (0, 0, 255), -1)
        # (可选) 在框旁边显示信息
        infoText = f"Scale: {bestMatch['scale']:.2f}, Conf: {bestMatch['confidence']:.3f}"
        textOrg = (bestMatch['topLeft'][0], bestMatch['topLeft'][1] - 10) # 文字放在框上方一点
        # 确保文字不会画到图像外部
        if textOrg[1] < 10: textOrg = (bestMatch['topLeft'][0], bestMatch['bottomRight'][1] + 20)
        cv2.putText(annotatedImage, infoText, textOrg, cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        # --- 10. 显示/保存 ---
        if debugVisualize:
            try:
                # 在窗口标题显示一些信息
                windowTitle = f"Best Match (Scale:{bestMatch['scale']:.2f}, Conf:{bestMatch['confidence']:.3f}) - Press Q to Quit"
                cv2.imshow(windowTitle, annotatedImage)
                print("\n按 'q' 键关闭图像窗口...")
                while True:
                    if cv2.waitKey(1) & 0xFF == ord('q'):
                        break
                cv2.destroyAllWindows()
            except cv2.error as e:
                 print(f"\n无法显示图像窗口 (可能缺少 GUI 支持): {e}")
                 # 可以选择将结果保存到文件
                 debugImagePath = 'debug_multiscale_match.png'
                 cv2.imwrite(debugImagePath, annotatedImage)
                 print(f"已将带标注的图像保存到: {debugImagePath}")
        return bestMatch, annotatedImage # 返回匹配信息和带标注的图像
    else:
        print("\n匹配完成，但在所有尝试的尺度下均未找到满足阈值的匹配。")
        return None # 未找到匹配


def nonMaxSuppression(boxes, scores, overlapThresh):
    """
    应用非极大值抑制来过滤重叠的边界框。
    Args:
        boxes (list of lists/tuples): 边界框列表，格式为 [x1, y1, x2, y2] 或 (x1, y1, x2, y2)。
        scores (list of floats): 每个边界框对应的置信度得分。
        overlapThresh (float): IoU (Intersection over Union) 阈值，用于判断是否重叠。
    Returns:
        list: 经过抑制后保留下来的边界框列表。
        list: 对应的保留下来的得分列表。
        list: 对应的保留下来的索引列表 (相对于原始输入)。
    """
    if len(boxes) == 0:
        return [], [], []
    # 将边界框转换为 NumPy 数组，数据类型设为 float 以便计算 IoU
    boxes = np.array(boxes, dtype="float")
    scores = np.array(scores, dtype="float")
    # 获取边界框坐标
    x1 = boxes[:, 0]
    y1 = boxes[:, 1]
    x2 = boxes[:, 2]
    y2 = boxes[:, 3]
    # 计算边界框面积
    area = (x2 - x1 + 1) * (y2 - y1 + 1) # +1 防止除零错误或面积为0
    # 根据得分对边界框进行排序（获取索引）
    idxs = np.argsort(scores)[::-1] # 从高到低排序
    pick_indices = [] # 用于存储最终保留的边界框的原始索引
    # 循环直到索引列表为空
    while len(idxs) > 0:
        # 获取得分最高的框的索引，并将其添加到 pick 列表中
        last = len(idxs) - 1
        i = idxs[last]
        pick_indices.append(i)
        # 计算当前最高分框与其他所有框的 IoU
        # 找到相交区域的左上角 (xx1, yy1) 和右下角 (xx2, yy2)
        xx1 = np.maximum(x1[i], x1[idxs[:last]])
        yy1 = np.maximum(y1[i], y1[idxs[:last]])
        xx2 = np.minimum(x2[i], x2[idxs[:last]])
        yy2 = np.minimum(y2[i], y2[idxs[:last]])
        # 计算相交区域的宽度和高度
        w = np.maximum(0, xx2 - xx1 + 1)
        h = np.maximum(0, yy2 - yy1 + 1)
        # 计算相交区域面积
        intersection = w * h
        # 计算 IoU：相交面积 / (框A面积 + 框B面积 - 相交面积)
        iou = intersection / (area[i] + area[idxs[:last]] - intersection + 1e-6) # 加 epsilon 防除零
        # 找到所有 IoU 大于阈值的框（包括当前框自身，但它会被删除）
        # 保留 IoU 小于等于阈值的框的索引
        idxs_to_keep = np.where(iou <= overlapThresh)[0]
        # 从 idxs 中删除当前框和所有重叠度高的框，只保留不怎么重叠的框的索引以进行下一轮
        # 注意：idxs_to_keep 是相对于 idxs[:last] 的索引，所以用它来选择 idxs[:last] 中的元素
        idxs = idxs[idxs_to_keep]
    # 从原始 boxes 和 scores 中选出被保留的项
    finalBoxes = boxes[pick_indices].astype("int") # 转回整数坐标
    finalScores = scores[pick_indices]
    return finalBoxes.tolist(), finalScores.tolist(), pick_indices


def findTemplateMulti(
        mainImagePath,
        templateImagePath,
        threshold=0.7, # 查找多个目标时，阈值通常需要设置得更高些
        scales=np.linspace(0.5, 1.2, 25), # 调整尺度范围和步长可能需要根据实际情况
        preprocessingMethod='blur',
        nmsOverlapThresh=0.3, # NMS 的 IoU 阈值，越小表示重叠容忍度越低
        debugVisualize=True
    ):
    """
    在主图像中使用多尺度模板匹配查找模板的所有实例，应用 NMS 并标注结果。
    Args:
        mainImagePath (str): 主图像（屏幕截图）的文件路径。
        templateImagePath (str): 模板图像（要查找的元素）的文件路径。
        threshold (float): 匹配得分阈值 (0.0 到 1.0)。只有高于此值的才被考虑。
        scales (iterable): 包含要尝试的缩放比例的列表或数组。
        preprocessingMethod (str): 应用于主图和模板的预处理方法。
        nmsOverlapThresh (float): 非极大值抑制的 IoU 阈值 (0.0 到 1.0)。
        debugVisualize (bool): 是否显示带有边界框的调试图像。
    Returns:
        tuple or None: 如果找到匹配，返回一个元组:
                       (finalMatchList, annotatedImage)
                       其中 finalMatchList 是一个列表，每个元素是一个包含
                       'topLeft', 'bottomRight', 'center', 'confidence', 'scale' 的字典。
                       annotatedImage 是带有所有匹配标注的原始主图像副本。
                       如果未找到匹配，返回 ([], mainImageOriginal) 或 None（取决于你的偏好）。
                       这里我们返回 ([], mainImageOriginal) 以便总是能获取图像。
    """
    # --- 1. 加载图像 ---
    if not os.path.exists(mainImagePath):
        print(f"错误：主图像文件未找到: {mainImagePath}")
        return [], None # 返回空列表和 None 图像
    if not os.path.exists(templateImagePath):
        print(f"错误：模板图像文件未找到: {templateImagePath}")
        return [], None
    mainImageOriginal = cv2.imread(mainImagePath, cv2.IMREAD_COLOR)
    templateOriginal = cv2.imread(templateImagePath, cv2.IMREAD_COLOR)
    if mainImageOriginal is None:
        print(f"错误：无法加载主图像: {mainImagePath}")
        return [], None
    if templateOriginal is None:
        print(f"错误：无法加载模板图像: {templateImagePath}")
        return [], None
    mainH, mainW = mainImageOriginal.shape[:2]
    templateH_orig, templateW_orig = templateOriginal.shape[:2]
    # --- 2. & 3. 预处理主图 ---
    print(f"对主图应用预处理方法: '{preprocessingMethod}'")
    try:
        mainProcessed = preprocessImage(mainImageOriginal, method=preprocessingMethod)
        if len(mainProcessed.shape) >= 3: # 确保预处理后是单通道
            print(f"错误：主图预处理后不是单通道！Shape: {mainProcessed.shape}")
            # 尝试强制转灰度
            mainProcessed = cv2.cvtColor(mainProcessed, cv2.COLOR_BGR2GRAY) if mainProcessed.shape[2] == 3 else cv2.cvtColor(mainProcessed, cv2.COLOR_BGRA2GRAY)
            print(f"已强制转换为主图灰度图。")
    except ValueError as e:
         print(f"主图预处理错误: {e}")
         return [], mainImageOriginal # 返回空列表和原始图像
    except Exception as e:
         print(f"主图预处理时发生未知错误: {e}")
         return [], mainImageOriginal
    # --- 初始化存储所有潜在匹配的列表 ---
    allPotentialMatches = [] # 存储所有尺度下超过阈值的匹配 (包含坐标、得分、尺度等)
    print(f"开始在 {len(scales)} 个尺度上进行模板匹配...")
    # --- 4. 迭代尺度 ---
    for scale in scales:
        # --- 5. 缩放模板 ---
        try:
            # 保持宽高比进行缩放
            resizedTemplateOriginal = imutils.resize(templateOriginal, width=int(templateW_orig * scale))
        except Exception as e:
            print(f"  跳过尺度 {scale:.2f}: 缩放时出错 - {e}")
            continue
        rH, rW = resizedTemplateOriginal.shape[:2]
        # 如果缩放后的模板比主图还大，或者尺寸无效，则跳过
        if rW > mainW or rH > mainH or rW <= 0 or rH <= 0:
            # print(f"  跳过尺度 {scale:.2f}: 模板尺寸 ({rW}x{rH}) 无效或超出主图 ({mainW}x{mainH})")
            continue
        # --- 5. 预处理缩放后的模板 ---
        try:
            templateProcessed = preprocessImage(resizedTemplateOriginal, method=preprocessingMethod)
            if len(templateProcessed.shape) >= 3: # 确保预处理后是单通道
                print(f"错误：尺度 {scale:.2f} 的模板预处理后不是单通道！Shape: {templateProcessed.shape}")
                templateProcessed = cv2.cvtColor(templateProcessed, cv2.COLOR_BGR2GRAY) if templateProcessed.shape[2] == 3 else cv2.cvtColor(templateProcessed, cv2.COLOR_BGRA2GRAY)
                print(f"已强制转换为模板灰度图。")
        except ValueError as e:
             print(f"模板预处理错误 (尺度 {scale:.2f}): {e}")
             continue # 跳过这个尺度
        except Exception as e:
             print(f"模板预处理时发生未知错误 (尺度 {scale:.2f}): {e}")
             continue
        # --- 6. 模板匹配 ---
        matchMethod = cv2.TM_CCOEFF_NORMED
        try:
            resultMap = cv2.matchTemplate(mainProcessed, templateProcessed, matchMethod)
        except cv2.error as e:
            print(f"  跳过尺度 {scale:.2f}: cv2.matchTemplate 失败 - {e}")
            print(f"    主图 shape: {mainProcessed.shape}, 类型: {mainProcessed.dtype}")
            print(f"    模板 shape: {templateProcessed.shape}, 类型: {templateProcessed.dtype}")
            continue
        # --- 7. 查找当前尺度的所有高分匹配点 ---
        # resultMap 的值范围是 [-1, 1] 或 [0, 1] 取决于方法，TM_CCOEFF_NORMED 是 [-1, 1]
        # 但通常我们只关心正相关，所以 threshold 一般 > 0
        loc = np.where(resultMap >= threshold)
        # loc 是一个元组 (row_indices, column_indices)
        count = 0
        for pt in zip(*loc[::-1]): # zip(*loc[::-1]) 会生成 (x, y) 对
            topLeft = pt
            score = resultMap[pt[1], pt[0]] # resultMap 是 (h, w) 索引，pt 是 (x, y)
            # 计算坐标
            bottomRight = (topLeft[0] + rW, topLeft[1] + rH)
            centerX = topLeft[0] + rW // 2
            centerY = topLeft[1] + rH // 2
            centerPos = (centerX, centerY)
            matchInfo = {
                'topLeft': topLeft,
                'bottomRight': bottomRight,
                'center': centerPos,
                'confidence': score,
                'scale': scale,
                'width': rW,
                'height': rH,
                # NMS 需要 [x1, y1, x2, y2] 格式的 box
                'box_for_nms': [topLeft[0], topLeft[1], bottomRight[0], bottomRight[1]]
            }
            allPotentialMatches.append(matchInfo)
            count += 1
        if count > 0:
            print(f"  尺度 {scale:.2f}: 找到 {count} 个潜在匹配点 (得分 >= {threshold})")
    print(f"\n总共找到 {len(allPotentialMatches)} 个潜在匹配点（跨所有尺度，应用 NMS 前）。")
    # --- 8. 应用非极大值抑制 (NMS) ---
    if not allPotentialMatches:
        print("未找到任何满足阈值的匹配项。")
        return [], mainImageOriginal.copy() # 返回空列表和原始图像副本
    # 准备 NMS 需要的数据
    boxes_for_nms = [m['box_for_nms'] for m in allPotentialMatches]
    scores_for_nms = [m['confidence'] for m in allPotentialMatches]
    print(f"应用 NMS (IoU 阈值: {nmsOverlapThresh})...")
    try:
        finalBoxes, finalScores, finalIndices = nonMaxSuppression(boxes_for_nms, scores_for_nms, nmsOverlapThresh)
    except Exception as e:
        print(f"NMS 过程中出错: {e}")
        print("将跳过 NMS，返回所有潜在匹配项。这可能导致大量重叠框。")
        # 可选：如果不进行NMS，直接使用 allPotentialMatches 作为结果
        finalMatchList = allPotentialMatches
        # 或者，如果 NMS 失败则返回错误
        # return [], mainImageOriginal.copy()
    else:
         print(f"NMS 完成，保留了 {len(finalIndices)} 个匹配项。")
         # 根据 NMS 保留的索引，构建最终的匹配列表
         finalMatchList = [allPotentialMatches[i] for i in finalIndices]
    # --- 9. 标注结果 ---
    annotatedImage = mainImageOriginal.copy()
    if finalMatchList:
        print("\n最终匹配结果:")
        for i, match in enumerate(finalMatchList):
            print(f"  匹配 {i+1}:")
            print(f"    置信度: {match['confidence']:.4f}")
            print(f"    尺度: {match['scale']:.2f}")
            print(f"    左上角: {match['topLeft']}")
            print(f"    中心点: {match['center']}")
            # 绘制矩形框 (蓝色)
            cv2.rectangle(annotatedImage, match['topLeft'], match['bottomRight'], (255, 0, 0), 2)
            # 绘制中心点 (黄色)
            cv2.circle(annotatedImage, match['center'], 4, (0, 255, 255), -1)
            # (可选) 在框旁边显示信息
            infoText = f"Conf: {match['confidence']:.2f}" # 只显示置信度，避免太 cluttered
            textOrg = (match['topLeft'][0], match['topLeft'][1] - 7)
            if textOrg[1] < 10: textOrg = (match['topLeft'][0], match['bottomRight'][1] + 15)
            cv2.putText(annotatedImage, infoText, textOrg, cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 0, 0), 1)
    # --- 10. 显示/保存 ---
    if debugVisualize:
        if not finalMatchList:
             print("\n没有找到最终匹配项，显示原始图像。")
             windowTitle = "No Matches Found - Press Q to Quit"
             cv2.imshow(windowTitle, annotatedImage) # 显示原始图像副本
        else:
             windowTitle = f"Found {len(finalMatchList)} Matches (NMS Thresh:{nmsOverlapThresh}) - Press Q to Quit"
             cv2.imshow(windowTitle, annotatedImage)
        print("\n按 'q' 键关闭图像窗口...")
        while True:
            key = cv2.waitKey(1) & 0xFF
            if key == ord('q'):
                break
        cv2.destroyAllWindows()
        # (可选) 保存带标注的图像
        # debugImagePath = 'debug_multiscale_multi_match.png'
        # cv2.imwrite(debugImagePath, annotatedImage)
        # print(f"已将带标注的图像保存到: {debugImagePath}")
    return finalMatchList, annotatedImage


def test():
    main_image_path = '../res/buttons/capital_attack.png'  # 替换为你的主图像路径
    template_image_path = '../res/capital/capitals/capital_sub_4_destroyed.png'  # 替换为你的模板图像路径
    findTemplateMulti(main_image_path, template_image_path, threshold=0.85)

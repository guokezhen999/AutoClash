import random
import time
import pyautogui
from enum import Enum

from Detections.DetectionTarget import findTargetSingle

class DeployDirection(Enum):
    """指定全局部署方向"""
    UP = (0, -1)    # 对应图像坐标系中的向上向量 (y减小)
    DOWN = (0, 1)   # 对应图像坐标系中的向下向量 (y增大)
    LEFT = (-1, 0)  # 对应图像坐标系中的向左向量 (x减小)
    RIGHT = (1, 0)  # 对应图像坐标系中的向右向量 (x增大)

    def __str__(self):
        return self.name

def getRandomDirction():
    return random.choice([DeployDirection.UP, DeployDirection.DOWN, DeployDirection.RIGHT, DeployDirection.LEFT])

def moveAndClick(targetX, targetY, button='left',
             moveDurationBase=0.3, moveSpeedVariance=0.2, clickOffset=6, screenRegion=None):
    # 1. 随机化目标点
    offsetX = random.uniform(-clickOffset, clickOffset)
    offsetY = random.uniform(-clickOffset, clickOffset)
    if screenRegion is not None:
        # print(f"x range: {screenRegion[0] + 5}, {screenRegion[2] - 5}")
        # print(f"y range: {screenRegion[0] + 5}, {screenRegion[2] - 5}")
        finalX = max(screenRegion[0] + 5, min(screenRegion[0] + screenRegion[2] - 5, targetX + offsetX))
        finalY = max(screenRegion[1] + 20, min(screenRegion[1] + screenRegion[3] - 20, targetY + offsetY))
    else:
        finalX = targetX + offsetX
        finalY = targetY + offsetY

    # 2. 随机化移动速度
    moveDuration = moveDurationBase + random.uniform(-moveDurationBase * moveSpeedVariance,
                                                     moveDurationBase * moveSpeedVariance)
    moveDuration = max(0.1, moveDuration)

    # 3. 使用缓动函数移动
    tween = random.choice([pyautogui.easeInQuad, pyautogui.easeOutQuad, pyautogui.easeInOutQuad])
    print(f"移动到 ({finalX},{finalY}) 附近, 准备点击...")
    pyautogui.moveTo(finalX, finalY, duration=moveDuration, tween=tween)
    sleepForRandomTime()

    # 4. 执行点击
    pyautogui.click(clicks=1, button=button)

def moveTo(targetX, targetY, duration=0.2):
    duration = duration * random.uniform(0.8, 1.5)
    tween = random.choice([pyautogui.easeInQuad, pyautogui.easeOutQuad, pyautogui.easeInOutQuad])
    pyautogui.moveTo(targetX, targetY, duration=duration, tween=tween)

def dragTo(targetX, targetY, duration=0.2):
    duration = duration * random.uniform(0.8, 1.5)
    tween = random.choice([pyautogui.easeInQuad, pyautogui.easeOutQuad, pyautogui.easeInOutQuad])
    pyautogui.dragTo(targetX, targetY, duration=duration, tween=tween, button='left')
    pyautogui.mouseUp()

def sleepForRandomTime(min=0.5, max=1.0):
    time.sleep(random.uniform(min, max))

def getPosByRatio(screenRegion, ratioX, ratioY):
    screenX, screenY, screenWidth, screenHeight = screenRegion
    return (int(screenX + screenWidth * ratioX),
            int(screenY + screenHeight * ratioY))

def getPosMoved(screenRegion, offsetX, offsetY, half=True):
    screenX, screenY, _, _ = screenRegion
    if half == True:
        return (int(screenX + offsetX / 2), int(screenY + offsetY / 2))
    else:
        return (int(screenX + offsetX), int(screenY + offsetY))

def getAbsolutePosThroughRelativePos(leftTopToRightBottomBounds, width, height):
    x1, y1, x2, y2 = leftTopToRightBottomBounds
    pos = (x1 * width, y1 * height, x2 * width, y2 * height)
    return pos

def getMidPoint(leftTopToRightBottomBounds):
    x1, y1, x2, y2 = leftTopToRightBottomBounds
    x = (x1 + x2) / 2
    y = (y1 + y2) / 2
    return (x, y)

def dragFromLeftToRight(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5)))

def dragFromLeftDownToRightUp(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5 + strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5 - strength)))

def dragFromDownToUp(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5, 0.5 + strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5, 0.5 - strength)))

def dragFromRightDownToLeftUp(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5 + strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5 - strength)))

def dragFromRightToLeft(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5)))

def dragFromRightUpToLeftDown(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5 - strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5 + strength)))

def dragFromUpToDown(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5, 0.5 - strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5, 0.5 + strength)))

def dragFromLeftUpToRightDown(screenRegion, strength = 0.3):
    moveTo(*(getPosByRatio(screenRegion, 0.5 - strength, 0.5 - strength)))
    dragTo(*(getPosByRatio(screenRegion, 0.5 + strength, 0.5 + strength)))

def dragRandomly(screenRegion, strength=0.3):
    dragFunc = random.choice([
        dragFromLeftToRight, dragFromLeftDownToRightUp,
        dragFromDownToUp, dragFromRightDownToLeftUp,
        dragFromRightToLeft, dragFromRightUpToLeftDown,
        dragFromUpToDown, dragFromLeftUpToRightDown
    ])
    dragFunc(screenRegion, strength)

def dragAccordeingToDirection(screenRegion, direction : DeployDirection, strength=0.3):
    if direction == DeployDirection.UP:
        dragFromUpToDown(screenRegion, strength)
    elif direction == DeployDirection.DOWN:
        dragFromDownToUp(screenRegion, strength)
    elif direction == DeployDirection.LEFT:
        dragFromLeftToRight(screenRegion, strength)
    elif direction == DeployDirection.RIGHT:
        dragFromRightToLeft(screenRegion, strength)

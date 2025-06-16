import cv2
from PIL import Image
import random

from Environments.BasicEnv import BasicEnv
from Detections.DetectionBoundary import generateDeployPoints, detectBoundaryHSV, analyzeAllPolylineSegments
from Detections.DetectionTarget import findTargetSingle
from Utils.AutoOperations import dragAccordeingToDirection, getRandomDirction, sleepForRandomTime, moveAndClick, getPosMoved
from Environments.ArmyDetector import HomeArmy, HomeArmyDetector


class HomeAttack(BasicEnv):
    def __init__(self, screenRegion):
        super().__init__(screenRegion)

        self.mapRegion = (0.002, 0.086, 0.996, 0.719)
        self.armyRegion = (0.002, 0.831, 0.996, 0.998)
        self.numRegion = (0.003, 0.831, 0.996, 0.877)

        self.mapImgPath = (self.cacheDir / "home_attack_map.png").resolve()
        self.endAttackButtonPath = (self.buttonDir / "end_attack").resolve()

        self.hsvLower = (0, 165, 104)
        self.hsvUpper = (15, 202, 216)

        self.minPoints = 30

        self.detector = HomeArmyDetector()

        self.touchPosY = 836

    # 裁剪生成对战区域图像
    def generateMapImg(self):
        rawImg = Image.open(self.screenShotPath)
        width, height = rawImg.size
        LeftTopX, LeftTopY, RightBottomX, RightBottomY = self.mapRegion
        left = LeftTopX * width
        upper = LeftTopY * height
        right = RightBottomX * width
        lower = RightBottomY * height
        cropArea = (left, upper, right, lower)
        croppedImg = rawImg.crop(cropArea)
        croppedImg.save(self.mapImgPath)
        rawImg.close()
        croppedImg.close()

    # 检测是否是进攻页面
    def isAttackPage(self):
        findTargetSingle(self.screenShotPath, self.endAttackButtonPath)

    # 边缘检测并随机生成下兵点
    def getRandomPoints(self):
        image = cv2.imread(self.mapImgPath)
        height, width = image.shape[:2]
        print(width, height)
        contours = detectBoundaryHSV(self.mapImgPath, self.hsvLower, self.hsvUpper, minContourLength=200)
        print("num_contours = ", len(contours))
        segments = analyzeAllPolylineSegments(contours, epsilonFactor=0.02, minSegmentLength=50)
        for segment in segments:
            print(segment)
        points = generateDeployPoints(segments, width, height, self.direction)
        print(points)
        return points

    # 是否成下兵
    def isTroopsUseOut(self):
        for key in self.detector.armyNumDict.keys():
            if self.detector.armyNumDict[key] > 0:
                print("未完成下兵")
                return False
        print("已完成下兵")
        return True

    # 进攻
    def attack(self):
        # 得到战斗区域图片
        searchFlag = True
        # 生成随机点并判断是否满足数量要求
        while(searchFlag):
            self.direction = getRandomDirction()
            dragAccordeingToDirection(self.screenRegion, self.direction, 0.3)
            sleepForRandomTime(0.5, 0.7)
            self.captureScreen()
            self.generateMapImg()
            points = self.getRandomPoints()
            if len(points) > self.minPoints:
                searchFlag = False
            else:
                self.captureScreen()
                templatePath = (self.buttonDir / 'next_opponent.png').resolve()
                match = findTargetSingle(self.screenShotPath, templatePath)
                if match is not None:
                    pos = match.get('center')
                    pos = getPosMoved(self.screenRegion, *pos)
                    moveAndClick(*pos)
                    sleepForRandomTime(2, 2.5)
                else:
                    return False
        # 检测兵种，得到位置和数量
        self.detector.detect()
        while (not self.isTroopsUseOut()):
            # 根据兵种数量随机随取点
            keys = list(self.detector.armyNumDict.keys())
            random.shuffle(keys)
            for key in keys:
                nums = self.detector.armyNumDict[key] + 1
                touchPosX = self.detector.armyPosXDict[key]
                pos = getPosMoved(self.screenRegion,touchPosX, self.touchPosY)
                moveAndClick(*pos, clickOffset=6)
                for i in range(nums + 1):
                    pos = getPosMoved(self.screenRegion, *random.choice(points))
                    moveAndClick(pos[0], pos[1], moveDurationBase=0.03)
                    sleepForRandomTime(0, 0.1)
                if 100 <= key <= 104:
                    self.detector.armyNumDict[key] = 0
            # 再次判断
            self.captureScreen()
            self.detector.updateArmyNumDict(first=False)
        return self.terminateAndEnterGame()




if __name__ == '__main__':
    from Utils.WindowTools import activateApp, getWindowInfo

    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds: dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    print(windowRegion)
    activateApp(app)

    attack = HomeAttack(windowRegion)
    attack.attack()

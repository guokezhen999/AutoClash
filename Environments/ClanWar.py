import random

import cv2
import pyautogui
from PIL import Image

from Detections.DetectionBoundary import generateDeployPoints, analyzeAllPolylineSegments, detectBoundaryHSV, \
    detectHsvRegionCoordinates
from Detections.DetectionTarget import findTemplateMulti, isGrayscaleByConversion, findTargetSingle
from Environments.ArmyDetector import HomeArmyDetector, HomeArmy
from Environments.BasicEnv import BasicEnv
from Utils.AutoOperations import dragFromUpToDown, getPosMoved, moveAndClick, sleepForRandomTime, getRandomDirction, \
    dragAccordeingToDirection, DeployDirection
from Utils.WindowTools import cropImageByRelativeCoordinates, cropImageByCoordinatesFromImage


class ClanWar(BasicEnv):
    def __init__(self, screenRegion):
        super().__init__(screenRegion)

        self.direction = None
        self.minPoints = 10

        self.mapRegion = (0.002, 0.086, 0.996, 0.719)
        self.armyRegion = (0.002, 0.831, 0.996, 0.998)
        self.numRegion = (0.003, 0.831, 0.996, 0.877)

        self.detector = HomeArmyDetector()

        self.mapImgPath = (self.cacheDir / "home_attack_map.png").resolve()
        self.endAttackButtonPath = (self.buttonDir / "end_attack").resolve()

        self.touchPosY = 836

    def find_opponent(self):
        move_pos = getPosMoved(self.screenRegion, 200, 300, False)
        moveAndClick(*move_pos, clickOffset=50)
        pyautogui.scroll(20)
        sleepForRandomTime()
        self.captureScreen()
        template_path = (self.buttonDir / "destroyed_village.png").resolve()
        matches = findTemplateMulti(self.screenShotPath, template_path)
        if matches is not None:
            locs = [match.get('center') for match in matches]
            loc = sorted(locs, key=lambda x: x[1])[0]
            pos = getPosMoved(self.screenRegion, *loc)
            moveAndClick(*pos)
        else:
            print("未找到进攻村庄！")
            return False
        template_path = (self.buttonDir / "clan_war_attack.png").resolve()
        search_flag = True
        while search_flag:
            self.captureScreen()
            match = findTargetSingle(self.screenShotPath, template_path)
            if match is not None:
                image = cropImageByRelativeCoordinates(self.screenShotPath, (0.0, 0.0, 1.0, 1.0))
                top, left = match.get('topLeft')
                bottom, right = match.get('bottomRight')
                image = cropImageByCoordinatesFromImage(image, (top, left, bottom, right))
                if isGrayscaleByConversion(image, threshold=0.9):
                    loc = sorted(locs, key=lambda x: x[1])[1]
                    pos = getPosMoved(self.screenRegion, *loc)
                    moveAndClick(*pos)
                    continue
                else:
                    pos = match.get('center')
                    pos = getPosMoved(self.screenRegion, *pos)
                    moveAndClick(*pos)
                    search_flag = False
                    self.captureScreen()
                    confirm_path = (self.buttonDir / "clan_war_attack_confirm.png").resolve()
                    match = findTargetSingle(self.screenShotPath, confirm_path)
                    if match is not None:
                        pos = match.get('center')
                        pos = getPosMoved(self.screenRegion, *pos)
                        moveAndClick(*pos)
                    attack_path = (self.buttonDir / "army_attack.png").resolve()
                    sleepForRandomTime()
                    self.captureScreen()
                    match = findTargetSingle(self.screenShotPath, attack_path)
                    if match is not None:
                        pos = match.get('center')
                        pos = getPosMoved(self.screenRegion, *pos)
                        moveAndClick(*pos)
        return True

    def start(self):
        if not self.find_opponent():
            return False
        sleepForRandomTime(5.0, 5.5)
        self.captureScreen()
        self.attack()
        return True


    # 是否成下兵
    def isTroopsUseOut(self):
        for key in self.detector.armyNumDict.keys():
            if key != HomeArmy.BALLOON and self.detector.armyNumDict[key]  > 0:
                print("未完成下兵")
                return False
        print("已完成下兵")
        return True

    def attack(self):
        # 得到战斗区域图片
        searchFlag = True
        # 生成随机点并判断是否满足数量要求
        self.direction = DeployDirection.DOWN
        # dragAccordeingToDirection(self.screenRegion, self.direction, 0.3)
        sleepForRandomTime(0.5, 0.7)
        self.captureScreen()
        lower = (24, 83, 67)
        higher = (31, 112, 206)
        coordinates = detectHsvRegionCoordinates(self.screenShotPath, lower, higher,
                                                 region=self.mapRegion, minArea=1)
        print(coordinates)
        if len(coordinates) > 0:
            left = min(coordinates, key=lambda x: x[0])[0]
            right = max(coordinates, key=lambda x: x[0])[0]
            up = min(coordinates, key=lambda x: x[1])[1]
            down = max(coordinates, key=lambda x: x[1])[1]
            coordinates = [coord for coord in coordinates
                           if coord[0] > (left + right) / 2.0 and coord[1] >(up + down) / 2.0]
        # 检测兵种，得到位置和数量
        self.detector.detect()
        while not self.isTroopsUseOut():
            # 根据兵种数量随机随取点
            keys = list(self.detector.armyNumDict.keys())
            random.shuffle(keys)
            for key in keys:
                if key != HomeArmy.BALLOON:
                    nums = self.detector.armyNumDict[key] + 1
                    touchPosX = self.detector.armyPosXDict[key]
                    pos = getPosMoved(self.screenRegion, touchPosX, self.touchPosY)
                    moveAndClick(*pos, clickOffset=6)
                    for i in range(nums + 1):
                        pos = getPosMoved(self.screenRegion, *random.choice(coordinates))
                        moveAndClick(pos[0], pos[1], moveDurationBase=0.03, screenRegion=self.screenRegion)
                        sleepForRandomTime(0, 0.2)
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
    activateApp(app)

    clan_war = ClanWar(windowRegion)
    clan_war.attack()

from Environments.BasicEnv import BasicEnv
from Environments.ArmyDetector import CapitalArmy, CapitalArmyDetector
from Detections.DetectionTarget import findTargetSingle
from Utils.AutoOperations import sleepForRandomTime, getPosMoved, moveAndClick, dragFromRightDownToLeftUp
from Detections.DetectionBoundary import detectHsvRegionCoordinates

import cv2
import random

class ClanCapitalAttack(BasicEnv):
    def __init__(self, screenRegion):
        super().__init__(screenRegion)
        self.attackMapRegion = (0.0, 0.0, 1.0, 0.735)

        self.imgGiveUpButtonPath = (self.buttonDir / "capital_attack_give_up_button.png").resolve()

        self.detector = CapitalArmyDetector()

        self.touchPosY = 836

    def isAttackStart(self):
        match = findTargetSingle(self.screenShotPath, self.imgGiveUpButtonPath)
        if match is None:
            return False
        return True

    def isTroopsUseOut(self):
        troops = []
        for key in self.detector.armyNumDict.keys():
            if key < 100 and self.detector.armyNumDict[key] > 0:
                troops.append(self.detector.armyNumDict[key])
        if (len(troops) == 0):
            return True
        return False

    def isSpellUseOut(self):
        spells = []
        for key in self.detector.armyNumDict.keys():
            if key >= 100 and self.detector.armyNumDict[key] > 0:
                spells.append(self.detector.armyNumDict[key])
        if len(spells) == 0:
            return True
        return False

    def isAttackEnd(self):
        templatePath = (self.buttonDir / "capital_attack_win.png").resolve()
        match = findTargetSingle(self.screenShotPath, templatePath, threshold=0.96)
        if match is None:
            return False
        else:
            return True

    def start(self):
        # 检测是否进入进攻页面
        flag = False
        for _ in range(5):
            self.captureScreen()
            if self.isAttackStart():
                flag = True
                break
            sleepForRandomTime(1.5, 2.0)
        if not flag:
            return False
        # 寻找进攻区域
        sleepForRandomTime(2.0, 3.0)
        dragFromRightDownToLeftUp(self.screenRegion, strength=0.05)
        sleepForRandomTime(1.5, 2.0)
        self.captureScreen()
        lower = (44, 103, 190)
        upper = (48, 115, 255)
        coordinates = detectHsvRegionCoordinates(self.screenShotPath, lower, upper,
                                                 region=self.attackMapRegion, minArea=1)
        print(len(coordinates), coordinates)
        self.detector.detect()
        # 进攻
        while not self.isTroopsUseOut():
            for key in self.detector.armyNumDict.keys():
                if key < 100:
                    print(key)
                    nums = self.detector.armyNumDict[key] + random.randint(0, 5)
                    touchPosX = self.detector.armyPosXDict[key]
                    pos = getPosMoved(self.screenRegion, touchPosX, self.touchPosY)
                    moveAndClick(*pos)
                    for i in range(nums + random.randint(1, 5)):
                        placePos = random.choice(coordinates)
                        print(placePos)
                        placePos = getPosMoved(self.screenRegion, *placePos)
                        print(placePos)
                        moveAndClick(*placePos, clickOffset=0, moveDurationBase=0.1, screenRegion=self.screenRegion)
                        sleepForRandomTime(0.01, 0.2)
            self.captureScreen()
            if self.isAttackEnd():
                self.terminateAndEnterGame()
                return True
            self.detector.updateArmyNumDictGray()
        while not self.isSpellUseOut():
            for key in self.detector.armyNumDict.keys():
                if key >= 100:
                    nums = self.detector.armyNumDict[key]
                    touchPosX = self.detector.armyPosXDict[key]
                    pos = getPosMoved(self.screenRegion, touchPosX, self.touchPosY)
                    moveAndClick(*pos)
                    for i in range(nums + 1):
                        placePos = random.choice(coordinates)
                        placePos = (placePos[0] - 200, placePos[1] - 100)
                        placePos = getPosMoved(self.screenRegion, *placePos)
                        moveAndClick(*placePos, clickOffset=10, moveDurationBase=0.1, screenRegion=self.screenRegion)
                        sleepForRandomTime(0.3, 0.5)
            self.captureScreen()
            if self.isAttackEnd():
                self.terminateAndEnterGame()
                return True
            self.detector.updateArmyNumDictGray()
        print("完成下兵")
        self.terminateAndEnterGame()
        return True

def test():
    from Utils.WindowTools import activateApp, getWindowInfo
    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds: dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    activateApp(app)

    attack = ClanCapitalAttack(windowRegion)
    attack.start()
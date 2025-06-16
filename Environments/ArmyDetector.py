from pathlib import Path
from enum import Enum

import cv2

from Detections.DetectionTarget import findTemplateMulti, findTargetSingle, isGrayscaleByConversion
from Detections.DetectionOCR import getDigitsAll
from Utils.WindowTools import cropImageByCoordinates

class HomeArmy:
    E_DRAGON = 0
    BALLOON = 1
    DRAGON = 2
    BARBARIAN_KING = 100
    ARCHER_QUEEN = 101
    MINION_PRINCE = 102
    GRAND_WARDEN = 103
    ROYAL_CHAMPION = 104

class HomeArmyDetector:
    def __init__(self):
        currentPath = Path(__file__)
        self.targetDir = (currentPath.parent / ".." / "res/armies/home").resolve()
        cacheDir = (currentPath.parent / "../cache").resolve()

        self.screenShotPath = (cacheDir / "screenShot.png").resolve()

        self.armyRegion = (0.002, 0.831, 0.996, 0.998)
        self.numRegion = (0.003, 0.831, 0.996, 0.877)

        self.nameDict = {
            HomeArmy.E_DRAGON : "e_dragon",
            HomeArmy.BALLOON : "balloon",
            HomeArmy.DRAGON: "dragon",

            HomeArmy.BARBARIAN_KING : "barbarian_king",
            HomeArmy.ARCHER_QUEEN : "archer_queen",
            HomeArmy.MINION_PRINCE : "minion_prince",
            HomeArmy.GRAND_WARDEN : "grand_warden",
            HomeArmy.ROYAL_CHAMPION : "royal_champion"
        }

        self.numPosXDict = {}
        self.armyNumDict = {}

    def updateArmyLabelPos(self):
        self.armyPosXDict = {}
        for key in self.nameDict.keys():
            templatePath = f"{str(self.targetDir)}/{self.nameDict[key]}.png"
            res = findTargetSingle(str(self.screenShotPath), templatePath, relativeRegion=self.armyRegion)
            if res is not None:
                self.armyPosXDict[key] = res.get('center')[0]
        print("Army pos:", self.armyPosXDict)

    def updateArmyNumDict(self, first=True):
        numPosXDict = getDigitsAll(str(self.screenShotPath), self.numRegion)
        self.armyNumDict = {}
        for key in self.armyPosXDict.keys():
            pos = self.armyPosXDict[key]
            for x in numPosXDict.keys():
                if x - pos > 0 and x - pos < 50:
                    self.armyNumDict[key] = numPosXDict[x]
            if first:
                if key >= 100 and key <= 104:
                    self.armyNumDict[key] = 1
        print("Army: ", self.armyNumDict)


    def detect(self):
        self.updateArmyLabelPos()
        self.updateArmyNumDict()

class CapitalArmy:
    MINER = 0
    SKELETON_SPELL = 100

class CapitalArmyDetector:
    def __init__(self):
        currentPath = Path(__file__)
        self.targetDir = (currentPath.parent / ".." / "res/armies/capital").resolve()
        cacheDir = (currentPath.parent / "../cache").resolve()

        self.screenShotPath = (cacheDir / "screenShot.png").resolve()

        self.armyRegion = (0.002, 0.831, 0.996, 0.998)
        self.numRegion = (0.003, 0.831, 0.996, 0.877)

        self.nameDict = {
            CapitalArmy.MINER : "miner",
            CapitalArmy.SKELETON_SPELL : "skeleton_spell"
        }

        self.numPosXDict = {}
        self.armyNumDict = {}

    def updateArmyLabelPos(self):
        self.armyPosXDict = {}
        for key in self.nameDict.keys():
            templatePath = f"{str(self.targetDir)}/{self.nameDict[key]}.png"
            res = findTargetSingle(str(self.screenShotPath), templatePath, relativeRegion=self.armyRegion)
            if res is not None:
                self.armyPosXDict[key] = res.get('center')[0]

    def updateArmyNumDict(self):
        numPosXDict = getDigitsAll(str(self.screenShotPath), self.numRegion)
        self.armyNumDict = {}
        for key in self.armyPosXDict.keys():
            pos = self.armyPosXDict[key]
            for x in numPosXDict.keys():
                if x - pos > 0 and x - pos < 50:
                    self.armyNumDict[key] = numPosXDict[x]
        print(self.armyNumDict)

    def updateArmyNumDictGray(self):
        for key in self.armyNumDict.keys():
            templatePath = f"{str(self.targetDir)}/{self.nameDict[key]}.png"
            res = findTargetSingle(str(self.screenShotPath), templatePath, relativeRegion=self.armyRegion)
            if res is not None:
                top, left= res.get('topLeft')
                bottom, right = res.get('bottomRight')
                image = cropImageByCoordinates(self.screenShotPath, (top, left, bottom, right))
                if (isGrayscaleByConversion(image)):
                    self.armyNumDict[key] = 0

    def detect(self):
        self.updateArmyLabelPos()
        self.updateArmyNumDict()

def test1():
    detector = HomeArmyDetector()
    detector.updateArmyLabelPos()
    detector.updateArmyNumDict()

    print(detector.armyPosXDict)
    print(detector.numPosXDict)
    print(detector.armyNumDict)

def test2():
    detector = CapitalArmyDetector()
    detector.updateArmyLabelPos()
    detector.updateArmyNumDict()

    print(detector.armyPosXDict)
    print(detector.numPosXDict)
    print(detector.armyNumDict)

def test3():
    detector = CapitalArmyDetector()
    detector.updateArmyNumDictGray()
from Utils.WindowTools import getWindowInfo, activateApp
import pyautogui
import pygame
import time


def getMousePosition():
    mouseX, mouseY = pyautogui.position()
    return mouseX, mouseY

def caculateRation(windowRegion, mouseX, mouseY):
    X, Y, width, height = windowRegion
    ratioX = float((mouseX - X) / width)
    ratioY = float((mouseY - Y) / height)
    return ratioX, ratioY

if __name__ == '__main__':
    app = 'MuMu安卓设备'
    window = getWindowInfo(app)[0]
    bounds : dict = window.get('bounds')
    windowRegion = (bounds.get('X'), bounds.get('Y'), bounds.get('Width'), bounds.get('Height'))
    print(windowRegion)
    activateApp(app)

    pygame.init()
    screen = pygame.display.set_mode((100, 50))  # 宽100, 高50
    pygame.display.set_caption("键盘监听器 (按ESC退出)")

    isRunning = True
    while isRunning:
        for event in pygame.event.get():
            if event.type == pygame.KEYDOWN:
                currentKey = event.key  # 获取按下的键的常量值
                if currentKey == pygame.K_SPACE:
                    mouseX, mouseY = getMousePosition()
                    ratioX, ratioY = caculateRation(windowRegion, mouseX, mouseY)
                    print(mouseX - windowRegion[0], mouseY - windowRegion[1])
                    print(f"按下位置比例：X={ratioX} Y={ratioY}")
                elif currentKey == pygame.K_ESCAPE:
                    isRunning = False

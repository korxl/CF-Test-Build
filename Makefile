THEOS ?= $(HOME)/theos
TARGET := iphone:clang:16.5:16.0
ARCHS := arm64

include $(THEOS)/makefiles/common.mk

TWEAK_NAME := CounterFlame
CounterFlame_FILES := src/CFMain.mm
CounterFlame_CFLAGS := -fobjc-arc -Wall -Wextra
CounterFlame_FRAMEWORKS := Foundation

include $(THEOS_MAKE_PATH)/tweak.mk

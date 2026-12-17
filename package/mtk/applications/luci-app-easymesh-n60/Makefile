include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-easymesh-n60
PKG_VERSION:=1
PKG_RELEASE:=2
PKG_BUILD_DIR:=$(BUILD_DIR)/$(PKG_NAME)
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/luci-app-easymesh-n60
  SECTION:=luci
  CATEGORY:=LuCI
  TITLE:=LuCI support for N60 Pro MediaTek EasyMesh
  DEPENDS:=+easymesh-n60 +luci-lua-runtime
  PKGARCH:=all
endef

define Package/luci-app-easymesh-n60/description
  N60 Pro EasyMesh status, MAPD topology and native MAPD wireless onboarding UI.
endef

define Build/Compile
endef

define Package/luci-app-easymesh-n60/install
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/controller
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/view/easymesh_n60
	$(INSTALL_DATA) ./luasrc/controller/easymesh_n60.lua $(1)/usr/lib/lua/luci/controller/
	$(INSTALL_DATA) ./luasrc/view/easymesh_n60/status.htm $(1)/usr/lib/lua/luci/view/easymesh_n60/
endef

$(eval $(call BuildPackage,luci-app-easymesh-n60))

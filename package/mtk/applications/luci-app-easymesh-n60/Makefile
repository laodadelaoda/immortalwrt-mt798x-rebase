include $(TOPDIR)/rules.mk

PKG_NAME:=luci-app-easymesh-n60
PKG_RELEASE:=1

include $(INCLUDE_DIR)/package.mk

define Package/luci-app-easymesh-n60
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=LuCI interface for N60 Pro MediaTek EasyMesh
  DEPENDS:=+luci-base +easymesh-n60
endef

define Package/luci-app-easymesh-n60/description
  N60 Pro LuCI status and safe controls for the native MediaTek WAPP,
  P1905 and MAPD EasyMesh stack. MAPD retains automatic role selection.
endef

define Package/luci-app-easymesh-n60/install
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/controller
	$(INSTALL_DIR) $(1)/usr/lib/lua/luci/view/easymesh_n60
	$(INSTALL_DATA) ./luasrc/controller/easymesh_n60.lua $(1)/usr/lib/lua/luci/controller/
	$(INSTALL_DATA) ./luasrc/view/easymesh_n60/status.htm $(1)/usr/lib/lua/luci/view/easymesh_n60/
endef

$(eval $(call BuildPackage,luci-app-easymesh-n60))

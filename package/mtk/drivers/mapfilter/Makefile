include $(TOPDIR)/rules.mk

# Keep the vendor MAPFILTER compatibility patch strict and reproducible.
# --binary preserves CRLF patch/source bytes; --strip-trailing-cr is not a GNU patch option.
export PATCH := patch --fuzz=0 --binary
PATCH_DIR:=patches
include $(INCLUDE_DIR)/kernel.mk

PKG_NAME:=mapfilter
PKG_VERSION:=20250408
PKG_SOURCE:=$(PKG_NAME)-96f2afed.tar.bz2
PKG_SOURCE_URL:=https://github.com/laodadelaoda/immortalwrt-mt798x-rebase/releases/download/dl-sources-7.6.7.3
PKG_HASH:=3928c6614b84e74f1f1762cee61de8e422299e792f5f363dc369dfc0ed0f1714
PKG_BUILD_DIR:=$(KERNEL_BUILD_DIR)/$(PKG_NAME)

include $(INCLUDE_DIR)/package.mk

define KernelPackage/mapfilter
  CATEGORY:=MTK Properties
  SUBMENU:=Drivers
  TITLE:=MediaTek EasyMesh MAP netfilter support
  FILES:=$(PKG_BUILD_DIR)/mapfilter.ko
  AUTOLOAD:=$(call AutoLoad,80,mapfilter)
  DEPENDS:=+kmod-nf-conntrack
endef

define Build/Compile
	$(MAKE) -C "$(LINUX_DIR)" \
		$(KERNEL_MAKE_FLAGS) \
		M="$(PKG_BUILD_DIR)" \
		CONFIG_MAP_FILTER_SUPPORT=m \
		CONFIG_SUPPORT_OPENWRT=y \
		modules
endef

$(eval $(call KernelPackage,mapfilter))

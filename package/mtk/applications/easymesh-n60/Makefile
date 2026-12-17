include $(TOPDIR)/rules.mk

PKG_NAME:=easymesh-n60
PKG_VERSION:=7.6.7.3
PKG_RELEASE:=37
PKG_BUILD_DEPENDS:=datconf openssl libnl-tiny lua
PKG_BUILD_PARALLEL:=1

include $(INCLUDE_DIR)/package.mk
include $(INCLUDE_DIR)/kernel.mk

define Package/easymesh-n60
  SECTION:=net
  CATEGORY:=Network
  TITLE:=MTK EasyMesh binaries and config for N60 Pro
  DEPENDS:=+kmod-mapfilter +libnl-tiny +libkvcutil +libopenssl +datconf-lua
endef

define Package/easymesh-n60/description
  Source-built MediaTek 7.6.7.3 WAPP/MAPD/P1905 EasyMesh stack for N60 Pro,
  using the matching vendor source archives and N60-specific runtime configs.
endef

# Canonical lock owns archive hashes; verify before extracting any vendor source.
# Register the four manually assembled vendor archives with OpenWrt's native
# download target. Archive names, URLs and hashes remain sourced only from Lock.
easymesh_lock_field = $(shell python3 -c 'import json; d=json.load(open("$(TOPDIR)/package/mtk/vendor-sources.lock.json")); print(next(s["$(2)"] for s in d["sources"] if s["id"]=="$(1)"))')
# OpenWrt download.pl appends FILE to each URL; the lock intentionally stores
# the canonical full asset URL, so pass its containing directory to Download.
easymesh_lock_url_base = $(patsubst %/$(call easymesh_lock_field,$(1),archive),%,$(call easymesh_lock_field,$(1),url))

define Download/easymesh-wappd
  PROTO:=default
  FILE:=$(call easymesh_lock_field,wappd,archive)
  URL:=$(call easymesh_lock_url_base,wappd)
  HASH:=$(call easymesh_lock_field,wappd,sha256)
endef
$(eval $(call Download,easymesh-wappd))

define Download/easymesh-mapd
  PROTO:=default
  FILE:=$(call easymesh_lock_field,mapd,archive)
  URL:=$(call easymesh_lock_url_base,mapd)
  HASH:=$(call easymesh_lock_field,mapd,sha256)
endef
$(eval $(call Download,easymesh-mapd))

define Download/easymesh-1905daemon
  PROTO:=default
  FILE:=$(call easymesh_lock_field,1905daemon,archive)
  URL:=$(call easymesh_lock_url_base,1905daemon)
  HASH:=$(call easymesh_lock_field,1905daemon,sha256)
endef
$(eval $(call Download,easymesh-1905daemon))

define Download/easymesh-libmapd
  PROTO:=default
  FILE:=$(call easymesh_lock_field,libmapd,archive)
  URL:=$(call easymesh_lock_url_base,libmapd)
  HASH:=$(call easymesh_lock_field,libmapd,sha256)
endef
$(eval $(call Download,easymesh-libmapd))

define Build/Prepare
	set -eu; \
	python3 ./scripts/n60-vendor-source-transforms.py verify-lock "$(TOPDIR)" --downloads "$(DL_DIR)"; \
	apply_patch_strict() { \
		patch_file="$$$$1"; patch_root="$$$$2"; \
		test -s "$$$$patch_file" || { echo "Missing patch: $$$$patch_file" >&2; exit 1; }; \
		printf 'LOCK APPLY PATCH: %s ROOT: %s\n' "$$$$patch_file" "$$$$patch_root"; \
		patch --batch --forward --fuzz=0 -d "$$$$patch_root" -p1 < "$$$$patch_file"; \
	}; \
	printf '%s\n' 'Checking N60 MT Wi-Fi / EasyMesh 7.6.7.3 compatibility lock'; \
	grep -qx 'CONFIG_MTK_MT_WIFI_DRIVER_VERSION_7673=y' $(TOPDIR)/.config || { echo "N60 EasyMesh requires MT Wi-Fi driver 7.6.7.3" >&2; exit 1; }; \
	grep -qx 'CONFIG_MTK_MAP_SUPPORT=y' $(TOPDIR)/.config || { echo "N60 EasyMesh requires MTK MAP support" >&2; exit 1; }; \
	grep -qx 'CONFIG_MTK_MAP_R2_VER_SUPPORT=y' $(TOPDIR)/.config || { echo "N60 EasyMesh requires MTK MAP R2 support" >&2; exit 1; }; \
	grep -qx 'CONFIG_MTK_MAP_R3_VER_SUPPORT=y' $(TOPDIR)/.config || { echo "N60 EasyMesh requires MTK MAP R3 support" >&2; exit 1; }; \
	DRIVER_MAKEFILE="$(TOPDIR)/package/mtk/drivers/mt_wifi/Makefile"; \
	grep -Fqx 'PKG_VERSION:=7.6.7.3' "$$$$DRIVER_MAKEFILE" || { echo "MT Wi-Fi 7.6.7.3 package version declaration missing" >&2; exit 1; }; \
	rm -rf $(PKG_BUILD_DIR); mkdir -p $(PKG_BUILD_DIR); \
	tar -xjf '$(DL_DIR)/wappd-80ca5724.tar.bz2' -C $(PKG_BUILD_DIR); \
	tar -xjf '$(DL_DIR)/mapd-6eca4331.tar.bz2' -C $(PKG_BUILD_DIR); \
	tar -xjf '$(DL_DIR)/1905daemon-35234223.tar.bz2' -C $(PKG_BUILD_DIR); \
	tar -xjf '$(DL_DIR)/libmapd-0132d199.tar.bz2' -C $(PKG_BUILD_DIR); \
	patch_names="$$$$(python3 ./scripts/n60-vendor-lock.py patch-order --repo "$(TOPDIR)" --set easymesh --phase application)"; \
	test -n "$$$$patch_names" || { echo "EasyMesh application patch order is empty in vendor Lock" >&2; exit 1; }; \
	printf "LOCK APPLICATION PATCH: %s\n" "$$$$patch_names"; \
	for patch_name in $$$$patch_names; do apply_patch_strict "./patches/$$$$patch_name" "$(PKG_BUILD_DIR)"; done; \
	python3 ./scripts/n60-vendor-source-transforms.py normalize "$(PKG_BUILD_DIR)"; \
	patch_names="$$$$(python3 ./scripts/n60-vendor-lock.py patch-order --repo "$(TOPDIR)" --set easymesh --phase post_normalize)"; \
	test -n "$$$$patch_names" || { echo "EasyMesh post-normalize patch order is empty in vendor Lock" >&2; exit 1; }; \
	printf "LOCK POST-NORMALIZE PATCH: %s\n" "$$$$patch_names"; \
	for patch_name in $$$$patch_names; do \
		patch_root_suffix="$$$$(python3 ./scripts/n60-vendor-lock.py patch-root --repo "$(TOPDIR)" --set easymesh --phase post_normalize --name "$$$$patch_name")"; \
		patch_root="$(PKG_BUILD_DIR)"; \
		if [ -n "$$$$patch_root_suffix" ]; then patch_root="$$$$patch_root/$$$$patch_root_suffix"; fi; \
		printf "LOCK POST-NORMALIZE ROOT: %s -> %s\n" "$$$$patch_name" "$$$$patch_root"; \
		apply_patch_strict "./patches/$$$$patch_name" "$$$$patch_root"; \
	done; \
	python3 ./scripts/n60-vendor-source-transforms.py finalize "$(PKG_BUILD_DIR)"; \
	python3 ./scripts/n60-vendor-source-transforms.py generate-wts "$(PKG_BUILD_DIR)/mapd/wts_bss_info_config" "$(PKG_BUILD_DIR)/wts_bss_info_config"; \
	HOST_OPENSSL_INCLUDE_DIR="$(shell /usr/bin/env -u PKG_CONFIG_SYSROOT_DIR -u PKG_CONFIG_LIBDIR -u PKG_CONFIG_PATH /usr/bin/pkg-config --variable=includedir openssl)"; \
	HOST_OPENSSL_LIB_DIR="$(shell /usr/bin/env -u PKG_CONFIG_SYSROOT_DIR -u PKG_CONFIG_LIBDIR -u PKG_CONFIG_PATH /usr/bin/pkg-config --variable=libdir openssl)"; \
	test -s "$$$$HOST_OPENSSL_INCLUDE_DIR/openssl/evp.h" || { echo "Missing host OpenSSL development headers for production HMAC regression" >&2; exit 1; }; \
	test -s "$$$$HOST_OPENSSL_LIB_DIR/libcrypto.so" || { echo "Missing host OpenSSL libcrypto for production HMAC regression" >&2; exit 1; }; \
	python3 ./tests/test-openssl-hmac-production-regression.py \
		--source-root "$(PKG_BUILD_DIR)" \
		--openssl-include "$$$$HOST_OPENSSL_INCLUDE_DIR" \
		--openssl-lib-dir "$$$$HOST_OPENSSL_LIB_DIR" \
		--test-harness ./tests/test-openssl-hmac-production-regression.c \
		--output-dir "$(PKG_BUILD_DIR)/hmac-production-regression" \
		--compiler /usr/bin/cc; \
	python3 ./tests/test-dpp-source-contract.py "$(PKG_BUILD_DIR)" || { \
		echo "=== ACTUAL PATCHED wappd/map/map_1905.c: MAP role transition ===" >&2; \
		sed -n '/case WAPP_UPDATE_MAP_DEVICE_ROLE:/,/case WAPP_USER_SET_AVOID_SCAN_CAC:/p' "$(PKG_BUILD_DIR)/wappd/map/map_1905.c" >&2; \
		exit 1; \
	}
endef

# Match the prebuilt MAPD/WAPP ABI layout only; keep N60 6GHz and radio-teardown runtime features disabled.
define Build/Compile
	set -eu; \
	TARGET_EASYMESH_CFLAGS="$(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -DMAPD_PREBUILT_6E_ABI_LAYOUT -DMAPD_PREBUILT_RADIO_TEARDOWN_ABI"; \
	OPENWRT_EASYMESH_CFLAGS="$$$$TARGET_EASYMESH_CFLAGS -DCONFIG_SUPPORT_OPENWRT"; \
	WAPP_UAPI_DIR="$(TOPDIR)/target/linux/mediatek/files-6.12/include/uapi/linux/wapp"; \
	test -s "$$$$WAPP_UAPI_DIR/wapp_cmm_type.h" || { echo "Missing MTK WAPP UAPI header: $$$$WAPP_UAPI_DIR/wapp_cmm_type.h" >&2; exit 1; }; \
	test -s "$$$$WAPP_UAPI_DIR/mt_wlan_cmm_oid.h" || { echo "Missing MTK WAPP OID header: $$$$WAPP_UAPI_DIR/mt_wlan_cmm_oid.h" >&2; exit 1; }; \
	$(MAKE) -C $(PKG_BUILD_DIR)/libmapd \
		CC="$(TARGET_CC)" \
		CFLAGS="$(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -DSUPPORT_MULTI_AP -DMAP_R2 -DMAP_R3 -Werror -g" \
		LDFLAGS="$(TARGET_LDFLAGS)" \
		all; \
	LUA_INCLUDE_DIR="$(STAGING_DIR)/usr/include"; \
	test -s "$$$$LUA_INCLUDE_DIR/lua.h" || { echo "Missing target Lua 5.1 headers: $$$$LUA_INCLUDE_DIR/lua.h" >&2; exit 1; }; \
	$(TARGET_CC) $(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -DSUPPORT_MULTI_AP -Wall -shared -fPIC \
		-I"$$$$LUA_INCLUDE_DIR" -I"$(PKG_BUILD_DIR)/libmapd/include" \
		"$(TOPDIR)/package/mtk/applications/easymesh-n60/src/map_helper.c" \
		-L"$(PKG_BUILD_DIR)/libmapd" -Wl,-rpath-link,"$(PKG_BUILD_DIR)/libmapd" \
		-lmapd_interface_client -o "$(PKG_BUILD_DIR)/map_helper.so"; \
	printf '%s\n' '#include <openssl/evp.h>' '#include <openssl/core_names.h>' '#include <openssl/params.h>' 'int main(void) { EVP_MAC *m = EVP_MAC_fetch(0, "HMAC", 0); EVP_MAC_free(m); return 0; }' > "$(PKG_BUILD_DIR)/openssl-provider-api-probe.c"; \
	$(TARGET_CC) $(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -Werror -c "$(PKG_BUILD_DIR)/openssl-provider-api-probe.c" -o "$(PKG_BUILD_DIR)/openssl-provider-api-probe.o" || { echo "Target OpenSSL lacks required provider EVP_MAC API" >&2; exit 1; }; \
	WAPP_COMPILE_LOG="$(PKG_BUILD_DIR)/wapp-compile.log"; \
	$(MAKE) -C $(PKG_BUILD_DIR)/wappd \
		TOPDIR="$(TOPDIR)" UAPD_INCLUDE_PATH="$(TOPDIR)/target/linux/mediatek/files-6.12/include/uapi/linux/wapp -I$(STAGING_DIR)/usr/include" CONFIG_SUPPORT_OPENWRT=y CONFIG_MAP_R2_SUPPORT=y CONFIG_MAP_R3_SUPPORT=y \
		CC="$(TARGET_CC) -Wno-error=address-of-packed-member -Wno-error=array-bounds -Wno-error=zero-length-bounds" EXTRA_CFLAGS="$(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -DMAPD_PREBUILT_6E_ABI_LAYOUT -Wno-error=address-of-packed-member -Wno-error=array-bounds -Wno-error=zero-length-bounds -I$(TOPDIR)/target/linux/mediatek/files-6.12/include/uapi/linux/wapp" \
		LDFLAGS="$(TARGET_LDFLAGS) -L$(STAGING_DIR)/usr/lib -lpthread -ldatconf -lkvcutil -lssl -lcrypto" \
		V=s all > "$$$$WAPP_COMPILE_LOG" 2>&1 || { cat "$$$$WAPP_COMPILE_LOG"; exit 1; }; \
	cat "$$$$WAPP_COMPILE_LOG"; \
	mkdir -p $(PKG_BUILD_DIR)/1905daemon/obj; \
	P1905_COMPILE_LOG="$(PKG_BUILD_DIR)/p1905-compile.log"; \
	EXTRA_CFLAGS="$(TARGET_CPPFLAGS) $(TARGET_CFLAGS) -DCONFIG_SUPPORT_OPENWRT -Wno-error=address-of-packed-member" $(MAKE) -C $(PKG_BUILD_DIR)/1905daemon \
		TOPDIR="$(TOPDIR)" ROOTDIR="$(TOPDIR)" \
		LINUXDIR="$(patsubst $(TOPDIR)/%,%,$(LINUX_DIR))" \
		STAGING_DIR="$(STAGING_DIR)" \
		CONFIG_MAP_R2_SUPPORT=y CONFIG_MAP_R3_SUPPORT=y MAP_R3_SUPPORT=y SWTICH_DSA_ARCH=y \
		CC="$(TARGET_CC) -Wno-error=address-of-packed-member" AR="$(TARGET_AR)" RANLIB="$(TARGET_RANLIB)" \
		LDFLAGS="$(TARGET_LDFLAGS) -L$(STAGING_DIR)/usr/lib -Wl,--no-as-needed -lpthread -lnl-tiny -lssl -lcrypto" \
		all > "$$$$P1905_COMPILE_LOG" 2>&1 || { cat "$$$$P1905_COMPILE_LOG"; exit 1; }; \
	if grep -Eq '(^|: )error:|make(\[[0-9]+\])?: \*\*\*' "$$$$P1905_COMPILE_LOG"; then cat "$$$$P1905_COMPILE_LOG"; echo "P1905 compiler log contains an error despite a successful make status" >&2; exit 1; fi; \
	cat "$$$$P1905_COMPILE_LOG"; \
	$(MAKE) -C $(PKG_BUILD_DIR)/mapd \
		TOPDIR="$(TOPDIR)" CONFIG_SUPPORT_OPENWRT=y CONFIG_MAP_R2_SUPPORT=y CONFIG_MAP_R3_SUPPORT=y \
		CC="$(TARGET_CC)" LDO="$(TARGET_CC)" \
		EXTRA_CFLAGS="$$$$OPENWRT_EASYMESH_CFLAGS" \
		LDFLAGS="$(TARGET_LDFLAGS) -L$(STAGING_DIR)/usr/lib" \
		version mapd mapd_cli > "$(PKG_BUILD_DIR)/mapd-compile.log" 2>&1 || { cat "$(PKG_BUILD_DIR)/mapd-compile.log"; exit 1; }; \
	if grep -Eq '(^|: )error:|make(\\[[0-9]+\\])?: \\*\\*\\*' "$(PKG_BUILD_DIR)/mapd-compile.log"; then cat "$(PKG_BUILD_DIR)/mapd-compile.log"; echo "MAPD compiler log contains an error despite a successful make status" >&2; exit 1; fi; \
	cat "$(PKG_BUILD_DIR)/mapd-compile.log"; \
	test -x $(PKG_BUILD_DIR)/wappd/wapp; \
	test -x $(PKG_BUILD_DIR)/wappd/wappctrl; \
	test -x $(PKG_BUILD_DIR)/wappd/wifi_config_save.lua || { echo "Missing vendor WAPP wifi_config_save Lua helper" >&2; exit 1; }; \
	test -x $(PKG_BUILD_DIR)/mapd/mapd; \
	test -x $(PKG_BUILD_DIR)/mapd/mapd_cli || { echo "Missing MAPD control CLI: mapd_cli" >&2; exit 1; }; \
	test -x $(PKG_BUILD_DIR)/1905daemon/p1905_managerd; \
	test -s $(PKG_BUILD_DIR)/1905daemon/ethernet/libeth_1905ops.so; \
	test -s $(PKG_BUILD_DIR)/libmapd/libmapd_interface_client.so; \
	test -s $(PKG_BUILD_DIR)/map_helper.so || { echo "Native MAPD Lua helper failed to build" >&2; exit 1; }; \
	test -s $(PKG_BUILD_DIR)/wappd/config_and_icon_files/wapp_ap.conf || { echo "Missing vendor WAPP runtime config: $(PKG_BUILD_DIR)/wappd/config_and_icon_files/wapp_ap.conf" >&2; exit 1; }
endef

define Package/easymesh-n60/install
	$(INSTALL_DIR) $(1)/usr/bin $(1)/usr/sbin $(1)/usr/lib $(1)/usr/lib/lua $(1)/usr/share/licenses/easymesh-n60 $(1)/etc $(1)/etc/map $(1)/etc/init.d $(1)/etc/rc.wps $(1)/etc/uci-defaults
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/map_helper.so $(1)/usr/lib/lua/
	$(INSTALL_DATA) ./files/usr/share/licenses/easymesh-n60/Apache-2.0.txt $(1)/usr/share/licenses/easymesh-n60/
	# The vendor archive ships the MAP R3 Enrollee defaults; install them so WAPP can initialize DPP without a test Configurator key.
	test -s $(PKG_BUILD_DIR)/wappd/config_and_icon_files/dpp_cfg.txt
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/wappd/config_and_icon_files/dpp_cfg.txt $(1)/etc/dpp_cfg.txt
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/wappd/wapp $(1)/usr/bin/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/wappd/wappctrl $(1)/usr/bin/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/wappd/wifi_config_save.lua $(1)/usr/bin/wifi_config_save
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/mapd/mapd $(1)/usr/bin/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/mapd/mapd_cli $(1)/usr/sbin/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/1905daemon/p1905_managerd $(1)/usr/bin/
	$(INSTALL_BIN) ./files/usr/bin/wapp-n60-wrapper $(1)/usr/bin/
	$(INSTALL_BIN) ./files/usr/sbin/generate-mapd-strng $(1)/usr/sbin/
	$(INSTALL_BIN) ./files/usr/sbin/easymesh-n60-diagnose $(1)/usr/sbin/
	$(INSTALL_BIN) ./files/usr/sbin/easymesh-n60-validate-wts $(1)/usr/sbin/
	$(INSTALL_BIN) ./files/usr/sbin/easymesh-n60-led $(1)/usr/sbin/
	$(INSTALL_BIN) ./files/etc/rc.wps/39-easymesh-n60 $(1)/etc/rc.wps/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/1905daemon/ethernet/libeth_1905ops.so $(1)/usr/lib/
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/libmapd/libmapd_interface_client.so $(1)/usr/lib/
	ln -sf libnl-tiny.so.1 $(1)/usr/lib/libnl-tiny.so
	$(INSTALL_DATA) ./files/etc/map/mapd_cfg $(1)/etc/map/
	$(INSTALL_DATA) ./files/etc/map/mapd_user.cfg $(1)/etc/map/
	$(INSTALL_DATA) ./files/etc/map/1905d.cfg $(1)/etc/map/
	# Generated from the matching MAPD vendor source; keep N60's dual-band profile in sync with MAPD upgrades.
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/wts_bss_info_config $(1)/etc/map/
	$(INSTALL_DATA) ./files/etc/ethernet_cfg.txt $(1)/etc/
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/wappd/config_and_icon_files/wapp_ap.conf $(1)/etc/wapp_ap.conf
	# N60 Pro uses both MTK radios; WAPP's conf_list parser separates files with semicolons.
	grep -q '^conf_list=' $(1)/etc/wapp_ap.conf
	sed -i 's#^conf_list=.*#conf_list=/etc/wapp_ap_ra0.conf;/etc/wapp_ap_rax0.conf#' $(1)/etc/wapp_ap.conf
	grep -Fqx 'conf_list=/etc/wapp_ap_ra0.conf;/etc/wapp_ap_rax0.conf' $(1)/etc/wapp_ap.conf
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/wappd/config_and_icon_files/wapp_ap_ra0_default.conf $(1)/etc/wapp_ap_ra0.conf
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/wappd/config_and_icon_files/wapp_ap_rax0_default.conf $(1)/etc/wapp_ap_rax0.conf
	$(INSTALL_BIN) ./files/etc/init.d/easymesh $(1)/etc/init.d/
	$(INSTALL_BIN) ./files/etc/uci-defaults/1001-easymesh-n60 $(1)/etc/uci-defaults/
endef

$(eval $(call BuildPackage,easymesh-n60))

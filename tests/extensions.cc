#include <cassert>
#include <string_view>

#define BUILDFLAG(flag) 0  // Phone, not IS_DESKTOP_ANDROID.
#define BASE_FEATURE(id, state) Feature id{#id, state}
struct Feature {
  std::string_view name;
  bool enabled;
};

namespace base {
constexpr bool FEATURE_ENABLED_BY_DEFAULT = true;
constexpr bool FEATURE_DISABLED_BY_DEFAULT = false;
struct FeatureList {
  enum Override { OVERRIDE_USE_DEFAULT, OVERRIDE_ENABLE_FEATURE, OVERRIDE_DISABLE_FEATURE };
  Override user_choice;
  bool IsFeatureOverriddenFromCommandLine(std::string_view name, Override state) {
    return name == "kBraveAndroidExtensions" && user_choice == state;
  }
  static bool IsEnabled(const Feature& feature) { return feature.enabled; }
};
}
namespace features {
// FEATURE
Feature kWebContentsDiscard{};
Feature kLazyBrowserInterfaceBroker{};
}
namespace chrome::android {
Feature kLoadAllTabsAtStartup{};
}
namespace variations {
struct FeatureOverrides {
  explicit FeatureOverrides(base::FeatureList&) {}
  void EnableFeature(Feature& feature) { feature.enabled = true; }
};
}
// STARTUP
// POLICY

int main() {
  using List = base::FeatureList;
  for (auto choice : {List::OVERRIDE_USE_DEFAULT, List::OVERRIDE_ENABLE_FEATURE,
                      List::OVERRIDE_DISABLE_FEATURE}) {
    List flags{choice};
    features::kWebContentsDiscard.enabled = false;
    features::kLazyBrowserInterfaceBroker.enabled = false;
    chrome::android::kLoadAllTabsAtStartup.enabled = false;
    if (choice != List::OVERRIDE_USE_DEFAULT)
      features::kBraveAndroidExtensions.enabled = choice == List::OVERRIDE_ENABLE_FEATURE;
    BraveRegisterFeatureOverrides(&flags);
    const bool expected = choice != List::OVERRIDE_DISABLE_FEATURE;
    assert(AreAndroidExtensionsAllowed() == expected);
    assert(features::kWebContentsDiscard.enabled == expected);
    assert(features::kLazyBrowserInterfaceBroker.enabled == expected);
    assert(chrome::android::kLoadAllTabsAtStartup.enabled == expected);
  }
}

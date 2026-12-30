"""Read-only skill packages and scenario declarations."""
from .adapter_plugin_eval import (
    ALLOWED_FLAGS,
    DENIED_FLAGS,
    G5_LABEL,
    SCHEMA_ID,
    PluginEvalIngest,
    PluginEvalProvenance,
    PluginLaunchConfig,
    PluginLaunchOutcome,
    ingest_plugin_eval,
    launch_plugin_eval,
    live_skip_results,
    read_plugin_eval_json,
)
from .compare import SkillComparison, SkillRunSnapshot, compare_skill_runs, render_comparison_markdown
from .owner_suites import CYCLES_1_10_2, OwnerIndex, OwnerMutation, OwnerScript, materialise_owner_suite
from .package import PackageFile, SkillPackage, load_skill_package
from .scenarios import Scenario, ScenarioSuite, load_scenarios, scenario_cases

__all__ = [
    'OwnerIndex', 'OwnerScript', 'OwnerMutation', 'CYCLES_1_10_2', 'materialise_owner_suite',
    'SkillComparison', 'SkillRunSnapshot', 'compare_skill_runs', 'render_comparison_markdown',
    'PluginLaunchConfig', 'PluginLaunchOutcome', 'launch_plugin_eval', 'ALLOWED_FLAGS', 'DENIED_FLAGS',
    'SCHEMA_ID', 'G5_LABEL', 'PluginEvalIngest', 'PluginEvalProvenance',
    'read_plugin_eval_json', 'ingest_plugin_eval', 'live_skip_results',
    'PackageFile', 'SkillPackage', 'load_skill_package',
    'Scenario', 'ScenarioSuite', 'load_scenarios', 'scenario_cases',
]

TYPE_CHECKING = False

if not TYPE_CHECKING:
    from modelrouter import _child_getattr

    __getattr__ = _child_getattr(__name__)

del TYPE_CHECKING

"""Query skill, structured aggregate builder, and deterministic SQL recipes."""

from app.agent.query_skill.recipes import (
    CompiledRecipe,
    RecipeError,
    compile_recipe,
    recipe_catalog,
)
from app.agent.query_skill.skill import get_query_skill, render_skill_brief
from app.agent.query_skill.structured import (
    QueryAggregateSpec,
    QueryFilter,
    QuerySpecError,
    aggregate_guide,
    compile_aggregate,
)

__all__ = [
    "CompiledRecipe",
    "QueryAggregateSpec",
    "QueryFilter",
    "QuerySpecError",
    "RecipeError",
    "aggregate_guide",
    "compile_aggregate",
    "compile_recipe",
    "get_query_skill",
    "recipe_catalog",
    "render_skill_brief",
]

from django.contrib import admin

from . import models

admin.site.register([
    models.ProductIdea,
    models.IdeaAssessment,
    models.CommitteeMeeting,
    models.CommitteeDecision,
    models.ProductProject,
    models.ProductRequirement,
    models.Recipe,
    models.RecipeComponent,
    models.Prototype,
    models.PackageLayout,
    models.PrototypeConclusion,
    models.PrototypeRemark,
    models.ChangeRequest,
])

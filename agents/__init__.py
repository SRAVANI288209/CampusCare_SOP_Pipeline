from .requirements_agent import RequirementsAgent
from .research_agent import ResearchAgent
from .sop_architect import SOPArchitectAgent
from .generation_agent import GenerationAgent
from .safety_agent import SafetyAgent
from .validation_agent import ValidationAgent
from .qa_agent import QAAgent
from .documentation_agent import DocumentationAgent
from .release_agent import ReleaseAgent

AGENT_CLASSES = {c.agent_id: c for c in (
    RequirementsAgent, ResearchAgent, SOPArchitectAgent, GenerationAgent, SafetyAgent,
    ValidationAgent, QAAgent, DocumentationAgent, ReleaseAgent)}

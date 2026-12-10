"""pasm: assembler and disassembler for the Polyglot ISA (docs/pasm.md)."""

from .assembler import Program, assemble
from .disasm import disassemble
from .lexer import AsmError

__all__ = ["AsmError", "Program", "assemble", "disassemble"]

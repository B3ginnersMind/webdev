import logging, os
from pathlib import Path
from dataclasses import dataclass, field
import mu.utils as utils
_UNSET_PATH = Path("/unset/path/to/nowhere")

# Decorator for dataclass with ordering
@dataclass(order=True)
class Release:
   """ Mediawiki release """
   main: int = 0
   major: int = 0
   minor: int = 0
   def __init__(self, lead: int | str = 0, major: int = 0, minor: int = 0) -> None:
      if isinstance(lead, str):
         parts = lead.split(".")
         if len(parts) < 2 or len(parts) > 3:
            utils.error_exit(f"Invalid release: {lead}")
         self.main = int(parts[0])
         self.major = int(parts[1])
         self.minor = int(parts[2])
      else:
         self.main = lead
         self.major = major
         self.minor = minor
   def __str__(self) -> str:
      return f"{self.main}.{self.major}.{self.minor}"

_UNSET_RELEASE = Release()

# Notes from a C++ programmer:
# In Dataclasses, mutable default values are not permitted, as otherwise all 
# instances would share the same object. The following is therefore prohibited:
#     release: Release = Release()
# The callable `default_factory` thus always returns a new object:
#     release: Release = field(default_factory=Release)
# _UNSET_RELEASE is a singleton object intended to indicate whether a genuine 
# Release has been specified.
# The lambda function "lambda: _UNSET_RELEASE" is a technical workaround to 
# bypass Dataclass validation. However, it always returns the same object. This:
#     release: Release | None = None
# would also be possible, but to do so, the type hints would have to be rewritten
# as "Release | None" throughout the code. It would also be possible to specify
#     @dataclass(frozen=True)
# as a decorator for the Release class.
@dataclass
class UpdateData:
   """
   Data for live and new Mediawiki files
   """
   mw_folder_live: Path = field(default_factory=lambda: _UNSET_PATH)
   release_live: Release = field(default_factory=lambda: _UNSET_RELEASE)
   mw_basefolder_new: Path = field(default_factory=lambda: _UNSET_PATH)
   release_new: Release = field(default_factory=lambda: _UNSET_RELEASE)
   mw_folder_new: Path = field(default_factory=lambda: _UNSET_PATH)
   php_command: str = "php"
   composer_command: str = "composer"
   user_owner: str = "www-data"
   group_owner: str = "www-data"
   dir_mode: int = int(0o750)
   file_mode: int = int(0o640)

   def release_basefolder(self) -> Path:
      """
      Returns the base folder for the new release, creating it if necessary.
      """
      # Operator == works always, since Release(0.0.0) is not a valid release, 
      # and Release(0.0.0) is the default value of release_new.
      if self.mw_basefolder_new == _UNSET_PATH or self.release_new == _UNSET_RELEASE:
         utils.error_exit("mw_basefolder_new and release_new must be set")
      rel_folder = self.mw_basefolder_new / \
                   f"{self.release_new.main}.{self.release_new.major}"
      if rel_folder.is_file():
         utils.error_exit(f"Release basefolder is a file: {rel_folder}")
      if not rel_folder.is_dir():
         os.makedirs(rel_folder)
      return rel_folder
   
   def show(self) -> None:
      logging.info(f"Live folder: {self.mw_folder_live}")
      logging.info(f"Live Mediawiki version: {self.release_live}")
      logging.info(f"Base download folder: {self.mw_basefolder_new}")
      logging.info(f"Requested release: {self.release_new}")
      if self.mw_folder_new != _UNSET_PATH:
         logging.info(f"New folder after download: {self.mw_folder_new}")
      logging.info(f"PHP command: {self.php_command}")
      logging.info(f"composer command: {self.composer_command}")
      logging.info(f"Owner: {self.user_owner}")
      logging.info(f"Group: {self.group_owner}")
      logging.info(f"Directory permissions: {self.dir_mode}")
      logging.info(f"File permissions: {self.file_mode}")
   
   def test_input(self):
      if not self.mw_folder_live.is_dir():
         utils.error_exit(f"Live Mediawiki folder does not exist: {self.mw_folder_live}")
      if (self.release_new.main == 0 
            or self.release_new.major == 0
         ):
         utils.error_exit(f"Invalid required release: {self.release_new}")

   def test_before_update(self):
      self.test_input()
      if (self.release_live.main == 0 
         or self.release_live.major == 0
         ):
         utils.error_exit(f"Invalid live release: {self.release_live}")
      if self.release_new <= self.release_live:
         utils.error_exit(f"Required release not newer than live release: {self.release_new} <= {self.release_live}")

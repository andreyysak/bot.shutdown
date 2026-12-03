import json
import logging
import sys


class JsonFormatter(logging.Formatter):
  def format(self, record: logging.LogRecord) -> str:
    data = {
      'time': self.formatTime(record),
      'level': record.levelname,
      'logger': record.name,
      'message': record.getMessage()
    }
    
    if record.exc_info:
      data['exception'] = self.formatException(record.exc_info)
      
    return json.dumps(data, ensure_ascii=False)
  
  
def setup_logging(level: int = logging.INFO) -> None:
  handler = logging.StreamHandler(sys.stdout)
  handler.setFormatter(JsonFormatter())
  logging.basicConfig(level=level, handlers=[handler], force=True)
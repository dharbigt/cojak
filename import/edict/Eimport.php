#!/usr/local/bin/php
<?

include("../config.php");
require("../Objects/oDB.php");
require("../library.php");

$database = new oDB;
set_time_limit(1000);

$fd = fopen("EDICT-UTF8.txt","r");

$Q = sprintf("DELETE FROM edict_index;");
$database->query = $Q;
$database->oDBquery();

$Q = sprintf("DELETE FROM edict_entries;");
$database->query = $Q;
$database->oDBquery();

while($inputBuffer = fgets($fd, 2048))
{
  $line = strtok($inputBuffer, "\n");

  list($chars,$entry) = split(" \[", $line);
  list($pron,$definition) = split("\] ", $entry);
  $uChars = chars2u($chars);
  $entryStringT = "";
  $entryStringS = "";

  if($definition != "") 
    {
      $i = 0;
      $uniqueID = md5($uChars.$pron.$definition.$tagchar);
      foreach($uChars as $char) 
	{
	  $i++;
	  $Q = sprintf("INSERT INTO edict_index VALUES
                         ('%s',
                          '%s',
                          '%s');",
		       $uniqueID,
		       $char,
		       $i);
	  $database->query = $Q;
	  $database->oDBquery();
	  $entryStringT = $entryStringT . "&#x". $char .";";
	}
      $Q = sprintf("INSERT INTO edict_entries VALUES
                         ('%s',
                          '%s',
                          '%s',
                          '%s',
                          '%s');",
		   $uniqueID,
		   mysql_real_escape_string($entryStringT, $database->identifier),
		   mysql_real_escape_string($pron, $database->identifier),
		   mysql_real_escape_string($definition, $database->identifier),
		   $i);
      $database->query = $Q;
      $database->oDBquery();
    }
}
fclose($fd);

?>
